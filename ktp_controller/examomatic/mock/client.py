# Standard library imports
import datetime

# Third-party imports
import httpx2

# Internal imports
import ktp_controller.examomatic.client
import ktp_controller.utils


async def create_koejajaka_token(
    *, ktpc_user_role: str = "invigilator", ktpc_user_id: int = 12345
) -> str:
    response = await ktp_controller.examomatic.client._post(
        "/mock/create_koejajaka_token",
        json={"ktpc_user_role": ktpc_user_role, "ktpc_user_id": ktpc_user_id},
    )
    token: str = response.json()["token"]
    return token


async def set_exam_info(
    *,
    exam_title: str,
    seconds_until_start: int = 30,
    duration_seconds: int = 15 * 60,
    lock_time_duration_seconds: int = 30,
    utcnow: datetime.datetime | None = None,
    number_of_duplicates: int = 0,
) -> httpx2.Response:
    if utcnow is None:
        utcnow = ktp_controller.utils.utcnow()
    return await ktp_controller.examomatic.client._post(
        "/mock/set_exam_info",
        json={
            "exam_title": exam_title,
            "start_time": (
                (utcnow + datetime.timedelta(seconds=seconds_until_start)).astimezone(
                    datetime.timezone(datetime.timedelta(hours=3))
                )
            ).isoformat(),
            "duration_seconds": duration_seconds,
            "lock_time_duration_seconds": lock_time_duration_seconds,
            "number_of_duplicates": number_of_duplicates,
        },
    )
