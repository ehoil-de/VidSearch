from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import shutil
import ssl
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import asyncpg
from dotenv import dotenv_values, set_key
from sqlalchemy.engine import make_url


def read_target(path: Path) -> tuple:
    values = dotenv_values(path)
    url = make_url(values["DATABASE_URL"])
    ca_path = Path(values["DATABASE_SSL_CA"]).resolve(strict=True)
    return url, ca_path


async def snapshot(connection) -> dict:
    async with connection.transaction(isolation="repeatable_read", readonly=True):
        tables = await connection.fetch("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename")
        result = {}
        for table in tables:
            name = table["tablename"]
            identifier = '"' + name.replace('"', '""') + '"'
            rows = await connection.fetch(f"SELECT to_jsonb(row_data)::text AS row_json FROM public.{identifier} AS row_data ORDER BY to_jsonb(row_data)::text COLLATE \"C\"")
            digest = hashlib.sha256()
            for row in rows:
                digest.update(row["row_json"].encode("utf-8"))
                digest.update(b"\n")
            result[name] = {"rows": len(rows), "sha256": digest.hexdigest()}
        return result


async def connect(url, ca_path=None):
    options = {"host": url.host, "port": url.port or 5432, "user": url.username, "password": url.password, "database": url.database, "timeout": 20}
    if ca_path:
        options["ssl"] = ssl.create_default_context(cafile=str(ca_path))
    return await asyncpg.connect(**options)


async def inspect_target(env_path: Path) -> None:
    url, ca_path = read_target(env_path)
    connection = await connect(url, ca_path)
    try:
        print("Target:", url.host)
        print("Version:", await connection.fetchval("SHOW server_version"))
        print("TLS:", await connection.fetchval("SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid()"))
        print("User tables:", await connection.fetchval("SELECT count(*) FROM pg_tables WHERE schemaname='public'"))
    finally:
        await connection.close()


async def restore(archive: Path, env_path: Path) -> None:
    url, ca_path = read_target(env_path)
    connection = await connect(url, ca_path)
    try:
        tables = await connection.fetchval("SELECT count(*) FROM pg_tables WHERE schemaname='public'")
        if tables:
            raise RuntimeError("Target is not empty; refusing to overwrite existing tables")
    finally:
        await connection.close()
    environment = {**os.environ, "PGPASSWORD": url.password}
    command = [
        "docker", "run", "--rm", "-i", "--network", "host",
        "--env", "PGPASSWORD", "--env", "PGSSLMODE=verify-full", "--env", "PGSSLROOTCERT=/rds-ca.pem",
        "--env", "PGCONNECT_TIMEOUT=20",
        "--mount", f"type=bind,src={ca_path},dst=/rds-ca.pem,readonly",
        "postgres:18-bookworm", "pg_restore", "--host", url.host,
        "--port", str(url.port or 5432), "--username", url.username, "--dbname", url.database,
        "--no-owner", "--no-acl", "--exit-on-error", "--single-transaction",
    ]
    with archive.open("rb") as source:
        subprocess.run(command, stdin=source, env=environment, check=True)
    print("Archive restored successfully")


async def verify(source_env: Path, target_env: Path, output: Path) -> None:
    source_url = make_url(dotenv_values(source_env)["DATABASE_URL"])
    target_url, ca_path = read_target(target_env)
    if (source_url.host, source_url.port, source_url.database) == (target_url.host, target_url.port, target_url.database):
        raise RuntimeError("Source and target must be different databases")
    source = await connect(source_url)
    target = await connect(target_url, ca_path)
    try:
        source_snapshot = await snapshot(source)
        target_snapshot = await snapshot(target)
        matched = source_snapshot == target_snapshot
        result = {"checked_at": datetime.now(UTC).isoformat(), "matched": matched, "tables": {
            name: {"source": source_snapshot.get(name), "target": target_snapshot.get(name), "matched": source_snapshot.get(name) == target_snapshot.get(name)}
            for name in sorted(source_snapshot.keys() | target_snapshot.keys())
        }}
        output.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as report:
            json.dump(result, report, ensure_ascii=False, indent=2)
        for name, checks in result["tables"].items():
            print(name, checks["source"]["rows"] if checks["source"] else "missing", "MATCH" if checks["matched"] else "MISMATCH")
        if not matched:
            raise RuntimeError("Source and target differ; refusing to activate the target")
    finally:
        await source.close()
        await target.close()


async def create_app_user(admin_env: Path, app_env: Path) -> None:
    admin_url, ca_path = read_target(admin_env)
    app_values = dotenv_values(app_env)
    app_url = make_url(app_values["DATABASE_URL"])
    if (admin_url.host, admin_url.port, admin_url.database) != (app_url.host, app_url.port, app_url.database):
        raise RuntimeError("Application and admin connections must target the same database")
    if app_url.username != "vidsearch_app" or not app_url.password:
        raise RuntimeError("Expected the dedicated vidsearch_app role and a nonempty password")
    connection = await connect(admin_url, ca_path)
    try:
        async with connection.transaction():
            if await connection.fetchval("SELECT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='vidsearch_app')"):
                raise RuntimeError("Application role already exists; refusing to replace its credentials")
            password = await connection.fetchval("SELECT quote_literal($1::text)", app_url.password)
            await connection.execute(f"CREATE ROLE vidsearch_app LOGIN PASSWORD {password} NOSUPERUSER NOCREATEDB NOCREATEROLE")
            database = '"' + admin_url.database.replace('"', '""') + '"'
            await connection.execute(f"GRANT CONNECT ON DATABASE {database} TO vidsearch_app")
            await connection.execute("GRANT USAGE ON SCHEMA public TO vidsearch_app")
            await connection.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO vidsearch_app")
            await connection.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO vidsearch_app")
            await connection.execute("ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO vidsearch_app")
            await connection.execute("ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO vidsearch_app")
        print("Dedicated application role created without schema administration permissions")
    finally:
        await connection.close()


async def activate(source_env: Path, target_env: Path, output: Path) -> None:
    await verify(source_env, target_env, output)
    suffix = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    backup = output.parent / f"local-env-before-rds-{suffix}"
    with source_env.open("rb") as source:
        descriptor = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "wb") as destination:
            shutil.copyfileobj(source, destination)
    values = dotenv_values(target_env)
    with tempfile.NamedTemporaryFile(dir=source_env.parent, mode="w", encoding="utf-8", delete=False) as destination:
        temporary_path = Path(destination.name)
        destination.write(source_env.read_text(encoding="utf-8"))
    try:
        set_key(temporary_path, "DATABASE_URL", values["DATABASE_URL"])
        set_key(temporary_path, "DATABASE_SSL_CA", values["DATABASE_SSL_CA"])
        os.replace(temporary_path, source_env)
    finally:
        temporary_path.unlink(missing_ok=True)
    print("Database configuration switched; restart existing API/Worker processes to use RDS")
    print("Previous environment saved:", backup)


def main():
    parser = argparse.ArgumentParser(description="Restore and verify VidSearch PostgreSQL migration without printing credentials")
    parser.add_argument("action", choices=["inspect", "restore", "verify", "create-app-user", "activate"])
    parser.add_argument("--target-env", type=Path, required=True)
    parser.add_argument("--source-env", type=Path, default=Path(".env"))
    parser.add_argument("--app-env", type=Path)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--report", type=Path, default=Path("backups/rds-verification.json"))
    args = parser.parse_args()
    if args.action == "inspect":
        asyncio.run(inspect_target(args.target_env))
    elif args.action == "restore":
        if not args.archive:
            parser.error("restore requires --archive")
        asyncio.run(restore(args.archive, args.target_env))
    elif args.action == "create-app-user":
        if not args.app_env:
            parser.error("create-app-user requires --app-env")
        asyncio.run(create_app_user(args.target_env, args.app_env))
    elif args.action == "verify":
        asyncio.run(verify(args.source_env, args.target_env, args.report))
    else:
        asyncio.run(activate(args.source_env, args.target_env, args.report))


if __name__ == "__main__":
    main()
