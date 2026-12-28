# 为 ACLt Protocol 作出贡献

> 当前协作政策：2026-11-19。详见[当前开发政策](docs/development-policy.md)。

本仓库当前由组织内协作者推进，组织外 Pull Request 暂停接收。贡献围绕具体问题、实现行为和可复现结果开展。

## 1. 可以贡献什么

协议对象、状态机、执行器、验证方法、资金与结算实现、模型、实验、反例、文档和维护工具都属于当前工作。变更说明指出它解决的问题及其实际影响。

## 2. 当前协议设计

Requester 与 Provider 承担任务和资源承诺。规划、派发、验证与结算是可由参与者执行的职能。执行与验证使用显式输入、方法和适用条件，履约估计用于能力与暴露决策。既有设计及后续调整依据见规范和 ADR；工程便利、版本命名和历史选择均可由维护者按实际工作重新评估。

## 3. 状态与版本处置

语义状态、实现支持情况和研究结论分别记录。`SemanticStatus` 与 V1 `VersionDisposition` 的术语见[术语表](docs/00-overview/terminology.md)。版本号和支持范围用于协作与兼容信息，维护者可以按实际变更调整。

## 4. 变更说明

说明问题、改前与改后行为、影响对象、实际验证和剩余工作。涉及数学性质时引用适用模型；缺少性质定义时链接已有研究问题。工程输入上限写明它保护的资源和实际支持范围，调整时验证受影响的输入。

## 5. 工作流

1. 核对自己的工作目录、当前基线和在途改动。
2. 实施已经获得授权的工作，保持一个文件同时只有一个写入者。
3. 运行与本次改动相称的检查，保留命令、退出码和失败结果。
4. 更新实际受影响的接口说明和当前入口；其余文档引用已有定义。
5. PR 发起人在正文末尾亲自签署 DCO，由发起人以外的人审阅。满足目标分支规则后，由有合并权限的人按现有分工合并。

本轮决定停用 SHA 清单校验、历史源码 pin 校验和协议摘要一致性判定；各入口的实施情况按本次改动和运行记录确认。摘要字段保留记录；`make manifests`、`make verify-source` 等旧 SHA 入口的本轮处置以[当前开发政策](docs/development-policy.md#2-sha-校验关闭)为准。普通文档修订按内容审查。

## 6. 提交说明模板

```text
Change:
Problem / counterexample:
Behavior before and after:
Affected objects/functions:
Checks run and results:
Remaining work:
Documents updated:
```

代理使用维护者指定的提交身份。代理不在提交或 PR 正文中填写 `Signed-off-by`。代理协助准备 PR 后，由发起人本人核对内容并签署。

## 7. 文档同步

接口定义放在相应规范，当前进展放在状态页，实测记录放在报告。修订实际受影响的位置即可；说明性引用优先使用链接。既有同步矩阵作为以往维护流程的背景，本轮按变更影响决定同步范围。

## 8. 验证与证据

检查合法输入、相关反例、边界和本次涉及的状态转换。测试与模型的结论使用实际输入、假设和环境。历史测试计数继续归属于原运行。现行测试及其日志说明本轮已执行的行为；摘要计算和记录不计为已完成一致性验证。

## 9. 审查

发起人以外的任何人都可以审阅，无需登记 DCO 邮箱或被指定为 reviewer。发起人不得批准自己的 PR。签署 DCO、批准和合并各自独立，审阅人无需为这份 PR 签署，也不会因批准而获得合并权限。

哪些批准计入合并条件由 [GitHub 分支规则](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets)决定。`main` 至少需要一位拥有写权限的审阅人批准。只读用户可参与讨论和审阅。

例如，甲发起 PR，乙有写权限并帮忙推送了最后一次代码改动。乙可以在推送后批准该 PR，无需再找第三人。新的代码改动仍会使旧批准失效，必须重新审阅。见[分支规则记录](docs/08-governance/public-repository-settings.md#pull-request-authors-and-reviewers)。

代理交付可定位的差异、运行结果和残留问题。审查重点是行为是否与当前目标一致、证据是否支持陈述、旧实现选择是否仍有必要，以及实现是否引入了未说明的输入或状态变化。

## 10. 联系与安全问题

技术讨论针对具体行为和论证。组织内协作按当前任务分工进行；安全问题使用 [SECURITY.md](SECURITY.md) 的联系入口。

## 11. 许可

项目工件采用 [Apache License 2.0](LICENSE)，另有标注的第三方材料保留其许可。[`study/`](study/README.md) 中封版的白皮书正文保留版权，修订以新版本加入，不改写已封版文件。来源和许可随贡献记录。

贡献采用 [DCO 1.1](https://developercertificate.org/)。同仓库 PR 由发起人本人在合并前确认整份贡献，在 PR 正文末尾另起一段填写 `Signed-off-by: 姓名 <邮箱>`。可在打开 PR 时填写，也可稍后编辑正文。请不要用独占一行的三个连字符分隔正文，以免 Git 把签名当作补丁内容。无需给同仓库的每个提交单独签署。组织外 PR 当前暂停接收。

`dco` 从 GitHub 事件的 `pull_request.user` 读取发起人。推送、编辑或重跑检查的人不会因此成为发起人。末段须有至少一条发起人的署名，审阅人、维护者和提交作者的其他署名不能替代它。发起人可使用以下两类邮箱。

- 在[目标分支的登记表](.github/dco-maintainers.txt)中与其 GitHub 数字账号 ID 对应的邮箱。新增邮箱需先在目标分支生效。账号改名后仍按 ID 核对。
- [GitHub 带 ID 的 noreply 地址](https://docs.github.com/en/account-and-profile/reference/email-addresses-reference)，格式为 `数字ID+当前登录名@users.noreply.github.com`。无需登记。仅含登录名的旧地址不能据此确认账号。

每行署名须包含非空姓名和一个邮箱。检查器按邮箱核对账号，忽略邮箱的大小写。它无法仅凭正文确认实际编辑人的身份，发起人须亲自签署。审阅人与代理均不得代填。合并前核对正文与最终改动是否一致。

本地可用 Bash、GitHub CLI 和 jq 核对已有 PR。请使用目标分支的检查器和登记表。下例读取 #256 的公开数据，替换 `N` 即可核对其他 PR。

```bash
N=256
pr=$(gh api "repos/ZeroMatrixTech/ACLt/pulls/$N") || exit 1
export PR_AUTHOR_ID PR_AUTHOR_LOGIN PR_BODY
PR_AUTHOR_ID=$(jq -r '.user.id' <<<"$pr")
PR_AUTHOR_LOGIN=$(jq -r '.user.login' <<<"$pr")
PR_BODY=$(jq -r '.body // ""' <<<"$pr")
python3 -B scripts/check-dco.py pr --base "$(jq -r '.base.sha' <<<"$pr")" \
  --head "$(jq -r '.head.sha' <<<"$pr")" --fork "$(jq -r '.head.repo.fork' <<<"$pr")" --body-env PR_BODY
```

`dco` 在 PR 阶段检查的是正文，落到 `main` 的却是合并时实际提交的说明，推送检查只核对实际提交中是否保留签名行，无法单独还原 PR 发起人。合并时提交的说明须为完整正文，最后一段是签名行。两种做法任选其一：

- 命令行：显式传入标题与正文，不依赖网页上的默认值。

  ```bash
  N=<PR 编号>
  gh pr merge "$N" --squash --subject "$(gh pr view "$N" --json title --jq .title) (#$N)" --body "$(gh pr view "$N" --json body --jq .body)"
  ```

- 网页：点击 Squash and merge 后先展开提交说明，确认内容是完整正文、最后一段是签名行，再确认合并。

GitHub 生成默认说明时会在正文后追加 `Co-authored-by`：PR 的提交有多位作者时，追加 `---------` 分隔行加共同作者行；提交说明自带 `Co-authored-by` 时，追加一段不带分隔行的共同作者行。`scripts/check-dco.py` 只剥离这两种形状，再读取其上的签名。

`496cc7f`（#219）与 `ec0f9c2`（#220）合并时只提交了标题，正文与签名没有进入 `main`，两次推送检查失败（运行 [44827653924](https://github.com/ZeroMatrixTech/ACLt/actions/runs/44827653924)、[46247385162](https://github.com/ZeroMatrixTech/ACLt/actions/runs/46247385162)）。两份 PR 正文末尾都有维护者签名。补签由加入本段的同一合并提交写入 `main`，原提交与失败记录保留。
