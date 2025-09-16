import json
import uuid
from typing import List, Optional, Union

import redis
from fastapi import APIRouter
from pydantic import BaseModel, Field

import os
import sys

current_file_path = os.path.abspath(__file__)
project_root = os.path.abspath(os.path.join(current_file_path, '..', '..', '..', '..', '..'))
if project_root not in sys.path:
    sys.path.append(project_root)


from packages.config.config import settings

router = APIRouter(
    tags=["Train Ticket Search Tool"],
)

redis_conn = redis.Redis(
    host=settings.REDIS_HOST,
    port=settings.REDIS_PORT,
    db=0,
    decode_responses=True
)


class SearchRequest(BaseModel):
    """
    /check-seat-availability 도구를 사용하기 위한 입력 파라미터입니다.
    사용자로부터 출발역, 도착역, 출발일 정보를 반드시 받아야 합니다.
    """
    dep_station: str = Field(..., description="열차가 출발하는 역 이름. 예: '수서', '동탄', '부산'", examples=["수서"])
    arr_station: str = Field(..., description="열차가 도착하는 역 이름. 예: '부산', '동대구'", examples=["부산"])
    dep_date: str = Field(..., description="조회할 출발 날짜. 반드시 'YYYY-MM-DD' 형식이어야 합니다.", examples=["2025-09-23"])


class CheckSeatAvailabilityResponse(BaseModel):
    """
    /check-seat-availability 도구의 실행 요청에 대한 응답입니다.
    실제 결과가 아닌, 결과를 조회할 수 있는 ID를 반환합니다.
    """
    result_id: str = Field(..., description="생성된 작업의 고유 ID. 이 ID를 사용하여 /results/{result_id} 도구로 결과를 조회할 수 있습니다.")
    status: str = Field("PENDING", description="현재 작업 상태. 'PENDING'은 '처리 중'을 의미합니다.")


class SeatInfo(BaseModel):
    """좌석 등급별 예매 가능 여부"""
    special: str = Field(..., description="특실 좌석 상태. '예약가능' 또는 '매진'.")
    general: str = Field(..., description="일반실 좌석 상태. '예약가능' 또는 '매진'.")


class TrainInfo(BaseModel):
    """개별 열차의 상세 정보"""
    train_type: str = Field(..., description="열차 종류 (예: SRT)")
    train_no: str = Field(..., description="열차 번호")
    dep_station: str = Field(..., description="출발역")
    arr_station: str = Field(..., description="도착역")
    dep_time: str = Field(..., description="출발 시각 (HH:MM 형식)")
    arr_time: str = Field(..., description="도착 시각 (HH:MM 형식)")
    duration: str = Field(..., description="소요 시간")
    seats: SeatInfo = Field(..., description="좌석 등급별 예매 가능 여부")
    booking_url: str = Field(..., description="예매 페이지 URL")


class GetResultResponse(BaseModel):
    """
    /results/{result_id} 도구의 최종 결과 응답입니다.
    작업의 최종 상태와 열차 정보 목록을 포함합니다.
    """
    status: str = Field(..., description="작업의 최종 상태. 'COMPLETED'는 성공, 'PENDING'은 처리 중, 'ERROR'는 실패를 의미합니다.")
    data: Optional[Union[List[TrainInfo], dict]] = Field(None, description="작업 상태가 'COMPLETED'일 경우, 조회된 열차 정보 목록이 여기에 포함됩니다.")


@router.post(
    "/check-seat-availability",
    response_model=CheckSeatAvailabilityResponse,
    summary="1단계: 열차 좌석 조회 작업 생성",
    description="""
사용자로부터 출발역, 도착역, 출발일을 입력받아 실시간 SRT 열차 정보를 조회하는 작업을 시작합니다.
이 도구는 결과를 즉시 반환하지 않고, 결과를 조회할 수 있는 `result_id`를 반환합니다.
에이전트는 이 `result_id`를 반드시 저장해 두었다가, 다음 단계에서 `GET /results/{result_id}` 도구를 호출해야 합니다.
"""
)
def check_seat_availability(request: SearchRequest):
    """
    사용자로부터 검색 조건을 받아 비동기 크롤링 작업을 생성합니다.
    - 고유한 result_id를 생성합니다.
    - 워커가 이해할 수 있는 형식으로 작업 데이터를 구성합니다.
    - Redis의 'crawling_queue'에 작업을 추가합니다.
    """
    result_id = str(uuid.uuid4())
    task = {
        "result_id": result_id,
        "params": request.dict()
    }
    redis_conn.lpush('crawling_queue', json.dumps(task))
    return CheckSeatAvailabilityResponse(result_id=result_id)


@router.get(
    "/results/{result_id}",
    response_model=GetResultResponse,
    summary="2단계: 열차 좌석 조회 결과 확인",
    description="""
1단계에서 받은 `result_id`를 사용하여, 비동기적으로 처리된 열차 조회 결과를 가져옵니다.
- `status`가 'PENDING'이면, 아직 작업이 처리 중이라는 의미이므로, 잠시 후 다시 시도해야 합니다.
- `status`가 'COMPLETED'이면, `data` 필드에 포함된 열차 정보 목록을 사용하여 사용자에게 답변할 수 있습니다.
- `status`가 'ERROR'이면, 작업 처리 중 문제가 발생했음을 의미합니다.
"""
)
def get_crawling_result(result_id: str):
    """
    `result_id`를 사용하여 Redis에서 크롤링 결과를 조회합니다.
    - 결과가 있으면: status="COMPLETED" 와 함께 데이터 반환
    - 결과가 없으면: status="PENDING" 반환 (워커가 아직 처리 중이거나, ID가 잘못되었거나, 결과가 만료된 경우)
    - 결과가 에러 메시지이면: status="ERROR" 와 함께 에러 내용 반환
    """
    result_key = f"result:{result_id}"
    result_json = redis_conn.get(result_key)

    if result_json:
        crawling_data = json.loads(result_json)
        if isinstance(crawling_data, dict) and 'error' in crawling_data:
            return GetResultResponse(status="ERROR", data=crawling_data)
        
        return GetResultResponse(status="COMPLETED", data=crawling_data)
    else:
        # 워커가 아직 결과를 저장하지 않았거나, TTL이 만료된 경우
        return GetResultResponse(status="PENDING", data=None)