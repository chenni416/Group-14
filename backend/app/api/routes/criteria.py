"""驗收條件的修改與建議 API，對應前端 contracts.ts 的 criteria。

規則見 app/services/criteria_change.py：每位成員都可以直接修改（立刻生效，不需要 Leader 同意），
每次都留下紀錄並通知負責人與 Leader；`decision` 只用來處理舊版留下的等待中建議。
"""

from fastapi import APIRouter

from app.api.deps import ProjectStore
from app.core.auth import CurrentMember
from app.schemas.criteria import CriteriaChange, CriteriaChangeInput, DecideCriteriaChangeInput
from app.services import criteria_change

router = APIRouter(tags=["驗收條件"])


@router.get(
    "/tasks/{task_id}/criteria/changes",
    operation_id="criteria.list",
    summary="驗收條件的修改紀錄與等待中的建議（新的在前）",
    response_model=list[CriteriaChange],
)
def list_changes(task_id: str, store: ProjectStore) -> list[CriteriaChange]:
    return criteria_change.list_changes(store, task_id)


@router.post(
    "/tasks/{task_id}/criteria/changes",
    operation_id="criteria.propose",
    summary="修改驗收條件：任何成員都可以改，立刻生效並留下紀錄",
    response_model=CriteriaChange,
)
def propose(task_id: str, body: CriteriaChangeInput, store: ProjectStore, me: CurrentMember) -> CriteriaChange:
    return criteria_change.propose(store, me, task_id, body)


@router.post(
    "/tasks/{task_id}/criteria/changes/{change_id}/decision",
    operation_id="criteria.decide",
    summary="處理舊版留下的等待中建議（接受或婉拒；之後不會再產生新的建議）",
    response_model=CriteriaChange,
)
def decide(
    task_id: str, change_id: str, body: DecideCriteriaChangeInput, store: ProjectStore, me: CurrentMember
) -> CriteriaChange:
    return criteria_change.decide(store, me, task_id, change_id, body)
