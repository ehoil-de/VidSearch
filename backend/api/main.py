# main.py

# FastAPI 모듈을 불러옵니다.
from fastapi import FastAPI

# FastAPI 앱을 생성합니다.
app = FastAPI()

# 루트 경로('/')에 GET 요청이 오면 아래 함수가 실행됩니다.
@app.get("/")
def read_root():
    # JSON 형태로 데이터를 반환합니다.
    return {"message": "Hello, FastAPI!"}