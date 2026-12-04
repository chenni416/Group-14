"""驗收條件的修改與建議 API，對應前端 contracts.ts 的 criteria。

規則見 app/services/criteria_change.py：Leader 直接改（立刻生效），負責人與審查者只能建議，
由 Leader 接受或婉拒；每次都留下紀錄並通知相關的人。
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
    summary="修改驗收條件：Leader 直接生效，負責人與審查者變成等 Leader 決定的建議",
    response_model=CriteriaChange,
)
def propose(task_id: str, body: CriteriaChangeInput, store: ProjectStore, me: CurrentMember) -> CriteriaChange:
    return criteria_change.propose(store, me, task_id, body)


@router.post(
    "/tasks/{task_id}/criteria/changes/{change_id}/decision",
    operation_id="criteria.decide",
    summary="Leader 接受或婉拒一個修改建議",
    response_model=CriteriaChange,
)
def decide(
    task_id: str, change_id: str, body: DecideCriteriaChangeInput, store: ProjectStore, me: CurrentMember
) -> CriteriaChange:
    return criteria_change.decide(store, me, task_id, change_id, body)
