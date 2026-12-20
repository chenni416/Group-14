"""驗收 API，對應前端 contracts.ts 的 acceptance。

前端 mock 實作（規則可直接當規格移植）：
- frontend/src/services/mock/collab.ts
- frontend/src/mocks/handlers/acceptance.ts

各端點是否已實作、資料來源（資料庫或記憶體）與是否需要登入，見 docs/api-status.md（由 scripts/route_status.py 產生）。
"""

from fastapi import APIRouter

from app.ai.llm import Llm
from app.api.deps import Db, ProjectId, ProjectStore
from app.core.auth import CurrentMember
from app.schemas.acceptance import AcceptanceCheck, AcceptanceRecord, SetAcTickInput
from app.schemas.task import Task
from app.services import acceptance_code, acceptance_state, projects, task_flow

router = APIRouter(tags=["驗收"])


@router.post(
    "/tasks/{task_id}/acceptance/check",
    operation_id="acceptance.check",
    summary="AI 驗收檢查（任何專案成員都可以；結果存進資料庫，所有人看到同一份）",
    response_model=AcceptanceCheck,
)
def check(
    task_id: str, store: ProjectStore, llm: Llm, me: CurrentMember, db: Db, project_id: ProjectId = None
) -> AcceptanceCheck:
    member_id = projects.parse_uuid(me.id)
    if member_id is None:  # 示範資料沒有連結 GitHub
        return task_flow.check_acceptance(store, task_id, llm)
    # 向 GitHub 讀這個 PR 的程式碼變更；讀不到時不會失敗，AI 退回只看 PR 摘要與檔名，並在結果裡說明原因
    code, note = acceptance_code.load_code_context(
        db, projects.require_current_project_id(db, member_id, project_id), store.find_task(task_id)
    )
    return task_flow.check_acceptance(store, task_id, llm, code, note)


@router.put(
    "/tasks/{task_id}/acceptance/ticks/{index}",
    operation_id="acceptance.setTick",
    summary="勾選或取消勾選一條驗收條件（任何專案成員都可以；不改變任務狀態）",
    response_model=Task,
)
def set_tick(task_id: str, index: int, body: SetAcTickInput, store: ProjectStore, me: CurrentMember) -> Task:
    return acceptance_state.set_tick(store, me, task_id, index, body.checked)


@router.get(
    "/tasks/{task_id}/acceptance/records",
    operation_id="acceptance.records",
    summary="驗收紀錄",
    response_model=list[AcceptanceRecord],
)
def records(task_id: str, store: ProjectStore) -> list[AcceptanceRecord]:
    store.find_task(task_id)
    # 新的在前；同一秒的紀錄以新增順序為準（排序是穩定的，所以先升冪再反轉）
    return list(reversed(sorted((r for r in store.records if r.task_id == task_id), key=lambda r: r.at)))
