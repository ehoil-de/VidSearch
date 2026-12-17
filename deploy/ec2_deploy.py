"""EC2 배포, SSM 접속과 시연 서버 수명주기 관리. 비밀 값은 출력하지 않는다."""

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import tarfile
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import boto3
from botocore.exceptions import ClientError
from dotenv import dotenv_values

from deploy.aws_runtime import write_runtime

ROOT = Path(__file__).resolve().parent.parent
ARTIFACTS = ROOT / "backups" / "ec2"
PROFILE, REGION, STACK = "vidsearch", "ap-southeast-2", "vidsearch-app"


def client(service):
    return boto3.Session(profile_name=PROFILE).client(service, region_name=REGION)


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as output:
        json.dump(value, output, ensure_ascii=False, indent=2)


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def instance_id():
    stacks = client("cloudformation").describe_stacks(StackName=STACK)["Stacks"]
    outputs = {entry["OutputKey"]: entry["OutputValue"] for entry in stacks[0].get("Outputs", [])}
    if "InstanceId" not in outputs:
        raise RuntimeError("EC2 스택 생성이 아직 완료되지 않았습니다.")
    return outputs["InstanceId"]


def latest():
    manifest = json.loads((ARTIFACTS / "latest.json").read_text())
    if not re.fullmatch(r"[a-z0-9._-]+", manifest["release"]):
        raise ValueError("잘못된 릴리스 이름입니다.")
    return manifest, ARTIFACTS / manifest["release"]


def package():
    release = datetime.now(UTC).strftime("%Y%m%dt%H%M%Sz").lower() + "-" + uuid.uuid4().hex[:8]
    directory = ARTIFACTS / release
    directory.mkdir(parents=True, mode=0o700)
    ca = write_runtime(ROOT / ".env", directory / "runtime.env", release)
    shutil.copyfile(ca, directory / "rds-ca-bundle.pem")
    shutil.copyfile(ROOT / "compose.aws.yml", directory / "compose.aws.yml")
    for name in ("install-on-host.sh", "ec2_smoke.py"):
        shutil.copyfile(ROOT / "deploy" / name, directory / name)
    for image in ("vidsearch-backend", "vidsearch-web"):
        subprocess.run(["docker", "image", "tag", image + ":ec2", image + ":" + release], check=True)
    images = directory / "images.tar.gz"
    with images.open("wb") as output:
        saving = subprocess.Popen(["docker", "image", "save", "vidsearch-backend:" + release, "vidsearch-web:" + release], stdout=subprocess.PIPE)
        compressing = subprocess.Popen(["gzip", "-1"], stdin=saving.stdout, stdout=output)
        saving.stdout.close()
        if compressing.wait() != 0 or saving.wait() != 0:
            raise RuntimeError("Docker 이미지 압축 실패")
    (directory / "images.sha256").write_text(digest(images) + "  images.tar.gz\n")
    subprocess.run(["docker", "compose", "--env-file", str(directory / "runtime.env"), "-f", str(directory / "compose.aws.yml"), "config", "--quiet"], check=True)
    with tarfile.open(directory / "bundle.tar.gz", "w:gz") as archive:
        for name in ("runtime.env", "rds-ca-bundle.pem", "compose.aws.yml", "install-on-host.sh", "ec2_smoke.py", "images.sha256"):
            archive.add(directory / name, arcname=name)
    for path in directory.iterdir():
        path.chmod(0o600)
    manifest = {"release": release, "bucket": dotenv_values(ROOT / ".env")["S3_BUCKET"], "bundle_sha256": digest(directory / "bundle.tar.gz"), "images_bytes": images.stat().st_size}
    write_json(directory / "manifest.json", manifest)
    write_json(ARTIFACTS / "latest.json", manifest)
    print(json.dumps(manifest), flush=True)


def run_remote(script, label, timeout=900):
    target = instance_id()
    ssm = client("ssm")
    command_id = ssm.send_command(InstanceIds=[target], DocumentName="AWS-RunShellScript", Parameters={"commands": ["bash -c " + shlex.quote(script)], "executionTimeout": [str(timeout)]}, TimeoutSeconds=timeout)["Command"]["CommandId"]
    print(json.dumps({"command_id": command_id, "instance": target, "action": label}), flush=True)
    deadline, previous = time.monotonic() + timeout + 60, None
    while time.monotonic() < deadline:
        try:
            result = ssm.get_command_invocation(CommandId=command_id, InstanceId=target)
        except ClientError as exc:
            if exc.response["Error"]["Code"] != "InvocationDoesNotExist":
                raise
            time.sleep(3)
            continue
        status = result["Status"]
        if status != previous:
            print(json.dumps({"action": label, "status": status}), flush=True)
            previous = status
        if status in {"Success", "Failed", "Cancelled", "TimedOut", "Cancelling"}:
            write_json(ARTIFACTS / f"{label}-result.json", result)
            if status != "Success":
                raise RuntimeError(f"원격 명령 실패: {label}. backups/ec2/{label}-result.json을 확인하세요.")
            return result
        time.sleep(3)
    raise TimeoutError("원격 명령 완료 대기 시간 초과")


def deploy():
    manifest, directory = latest()
    release, bucket = manifest["release"], manifest["bucket"]
    s3 = client("s3")
    for name in ("images.tar.gz", "bundle.tar.gz"):
        s3.upload_file(str(directory / name), bucket, f"deployments/{release}/{name}", ExtraArgs={"ServerSideEncryption": "AES256", "ContentType": "application/gzip", "Metadata": {"sha256": digest(directory / name)}})
        print(json.dumps({"uploaded": name, "bytes": (directory / name).stat().st_size}), flush=True)
    q = shlex.quote
    script = "\n".join([
        "set -euo pipefail", "umask 077",
        "for attempt in $(seq 1 100); do test -f /var/lib/vidsearch-bootstrap-ready && break; sleep 3; done",
        "test -f /var/lib/vidsearch-bootstrap-ready",
        f"install -d -m 0700 /opt/vidsearch/releases/{release}",
        f"cd /opt/vidsearch/releases/{release}",
        f"aws s3 cp {q(f's3://{bucket}/deployments/{release}/bundle.tar.gz')} bundle.tar.gz --only-show-errors --region {REGION}",
        f"echo '{manifest['bundle_sha256']}  bundle.tar.gz' | sha256sum -c -",
        "tar --no-same-owner --no-same-permissions -xzf bundle.tar.gz",
        f"aws s3 cp {q(f's3://{bucket}/deployments/{release}/images.tar.gz')} images.tar.gz --only-show-errors --region {REGION}",
        "bash install-on-host.sh",
    ])
    run_remote(script, "deploy")


def smoke():
    result = run_remote("set -euo pipefail\ncd /opt/vidsearch/current\ndocker compose --env-file runtime.env -f compose.aws.yml exec -T api python - < ec2_smoke.py", "smoke", timeout=600)
    # 검증 스크립트 출력은 토큰·설정 값을 포함하지 않는 결과 JSON이다.
    report = json.loads(result["StandardOutputContent"])
    write_json(ARTIFACTS / "smoke-report.json", report)
    print(json.dumps({"checks": len(report["checks"]), "success": report["success"], "openai_called": report["openai_called"]}), flush=True)
    if not report["success"]:
        raise RuntimeError("EC2 실제 검증 실패")


def tunnel():
    target = instance_id()
    plugin = ROOT / ".tools/session-manager-plugin/usr/local/sessionmanagerplugin/bin"
    environment = {**os.environ, "PATH": str(plugin) + os.pathsep + os.environ.get("PATH", "")}
    os.execvpe("aws", ["aws", "ssm", "start-session", "--profile", PROFILE, "--region", REGION, "--target", target, "--document-name", "AWS-StartPortForwardingSession", "--parameters", json.dumps({"portNumber": ["5173"], "localPortNumber": ["5173"]})], environment)


def db_query():
    py = (
        "import asyncio\n"
        "from backend.db.database import AsyncSessionLocal\n"
        "from backend.db.models import Video, SearchDocument\n"
        "from sqlalchemy import select, func, text\n"
        "async def main():\n"
        "    async with AsyncSessionLocal() as db:\n"
        "        ext=(await db.execute(text(\"SELECT extname,extversion FROM pg_extension WHERE extname='vector'\"))).fetchone()\n"
        "        print('=== pgvector ===')\n"
        "        print('  설치:',('있음 '+ext.extversion) if ext else '없음')\n"
        "        states=(await db.execute(select(SearchDocument.state,func.count().label('n')).group_by(SearchDocument.state))).all()\n"
        "        print('\\n=== search_documents 상태 ===')\n"
        "        [print(f'  {r.state}: {r.n}개') for r in states]\n"
        "        rows=(await db.execute(select(Video.filename,SearchDocument.kind,SearchDocument.state,SearchDocument.model).join(SearchDocument,SearchDocument.video_id==Video.id).order_by(Video.filename,SearchDocument.kind))).all()\n"
        "        print('\\n=== 임베딩 목록 ===')\n"
        "        [print(f'  [{r.state}] {r.filename} / {r.kind}') for r in rows]\n"
        "asyncio.run(main())\n"
    )
    escaped = py.replace("'", "'\\''")
    script = f"docker exec vidsearch-api-1 python3 -c '{escaped}'"
    result = run_remote(script, "db-query", timeout=60)
    print(result["StandardOutputContent"])
    if result["StandardErrorContent"]:
        print("STDERR:", result["StandardErrorContent"][:400])


def main():
    parser = argparse.ArgumentParser(description="VidSearch EC2 배포와 SSM 시연 접속")
    parser.add_argument("action", choices=["package", "deploy", "smoke", "tunnel", "db_query", "status", "stop", "start"])
    action = parser.parse_args().action
    if action == "package":
        package()
    elif action == "deploy":
        deploy()
    elif action == "smoke":
        smoke()
    elif action == "tunnel":
        tunnel()
    elif action == "db_query":
        db_query()
    elif action in {"stop", "start"}:
        target = instance_id()
        getattr(client("ec2"), action + "_instances")(InstanceIds=[target])
        print(json.dumps({"instance": target, "action": action}))
    else:
        target = instance_id()
        instance = client("ec2").describe_instances(InstanceIds=[target])["Reservations"][0]["Instances"][0]
        print(json.dumps({"instance": target, "state": instance["State"]["Name"], "type": instance["InstanceType"]}))


if __name__ == "__main__":
    main()
