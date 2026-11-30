"""branch 名稱 → 任務編號（規則見 docs/github.md 第 1 節）。

branch 由規劃時產生：`{prefix}/S{數字}-{slug}`（前端 lib/planning.ts 的 branchName），例如
`feat/S221-planning-split` → `S-221`。prefix 不限定，成員自己建立 branch 時打錯 prefix 仍能對應；
`S` 不分大小寫。解析不到時回傳 None（例如 `main`、`docs/readme`）。
"""

import re

_BRANCH = re.compile(r"^[\w.-]+/[sS](\d+)(?:-|$)")


def parse_task_code(branch: str) -> str | None:
    match = _BRANCH.match(branch.strip())
    return f"S-{match.group(1)}" if match else None
