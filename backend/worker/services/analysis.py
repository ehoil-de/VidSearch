from __future__ import annotations
import json
import os
from typing import Any
from openai import OpenAI
from dotenv import load_dotenv

load_dotenv()


# ==========================================
# 함수명: analyze_transcript
# 인자:
# - text: 전사된 전체 텍스트
# - model: 사용할 OpenAI 모델명
# - language: 전사 언어 코드 (요약 언어 결정에 사용)
# 반환값: summary(요약 텍스트)와 keywords(키워드 목록)를 담은 dict
# 작동 방식:
# - OpenAI Chat Completions API를 호출해 전사 텍스트를 요약하고 키워드를 추출한다.
# - JSON 모드를 사용해 구조화된 응답을 보장한다.
# - 응답을 파싱해 summary와 keywords를 반환한다.
# 작성자: 정태인
# 작성일: 2026-05-07
# ==========================================
def analyze_transcript(
    text: str,
    *,
    model: str = "gpt-4.1-mini",
    language: str = "en",
    hint: str = "",
) -> dict[str, Any]:
    if not text or not text.strip():
        raise ValueError("전사 텍스트가 비어 있습니다.")

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is not set.")

    client = OpenAI(api_key=api_key)

    system_prompt = (
        f"# Output language\n"
        f"ALL output text (summary, keywords, mvk) MUST be written in the language specified by language code '{language}'. "
        f"This rule overrides everything else, including the language of any user-provided hint.\n\n"

        "# Role\n"
        "- This service transcribes video audio, summarizes the transcript, and generates keywords so users can search and efficiently manage their video files.\n"
        "- Your role in this pipeline is to summarize the video and generate keywords to be stored in the system database.\n\n"

        "# Style (summary)\n"
        "- Write up to 5 sentences describing what this video is about.\n"
        "- Stop early if all key information is covered — do not pad to reach 5 sentences.\n"
        "- Take the user prompt into account, but do not be biased by it; use it only as a reference to ensure the summary is as accurate and balanced as possible.\n"
        "- Review your output and check for unnecessary sentences or biased content before finalizing.\n\n"

        "# Style (keywords)\n"
        "- Generate up to 10 single-word or short-phrase keywords capturing only the most essential information.\n"
        "- Stop early if all key information is covered — do not pad to reach 10 keywords.\n"
        "- From these keywords, select the 3 most important as MVK (Most Valuable Keywords).\n"
        "- Take the user prompt into account, but do not be biased by it; use it only as a reference.\n"
        "- Review your output and check for unnecessary keywords, verify that the MVK are truly the most critical, and ensure no bias.\n\n"

        "# Output format\n"
        "Respond only in valid JSON with exactly three fields:\n"
        "- \"summary\": string (up to 5 sentences)\n"
        "- \"keywords\": array of strings (up to 10 items)\n"
        "- \"mvk\": array of exactly 3 strings selected from keywords\n\n"

        f"Transcript:\n{text}"
    )

    user_prompt = hint if hint.strip() else "Analyze the transcript and return the JSON."

    response = client.chat.completions.create(
        model=model,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    )

    result = json.loads(response.choices[0].message.content)

    return {
        "summary": result.get("summary", ""),
        "keywords": result.get("keywords", []),
        "mvk": result.get("mvk", []),
    }


def analyze_clip_text(
    text: str,
    *,
    model: str = "gpt-4.1-mini",
    language: str = "ko",
) -> dict[str, Any]:
    if not text or not text.strip():
        raise ValueError("클립 자막이 비어 있습니다.")

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is not set.")

    client = OpenAI(api_key=api_key)

    system_prompt = (
        f"All output text must be written in the language specified by '{language}'.\n"
        "You create concise metadata for a saved video clip library item.\n"
        "Return only valid JSON with exactly these fields:\n"
        "- title: short string, up to 40 characters\n"
        "- description: 1-3 concise sentences explaining what happens in this clip\n"
        "- keywords: array of up to 6 short keywords\n\n"
        f"Clip transcript:\n{text}"
    )

    response = client.chat.completions.create(
        model=model,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": "Create clip library metadata."},
        ],
    )

    result = json.loads(response.choices[0].message.content)
    return {
        "title": result.get("title", ""),
        "description": result.get("description", ""),
        "keywords": result.get("keywords", []),
    }
