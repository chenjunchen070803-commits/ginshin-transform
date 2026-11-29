# 学习档案、证据和复习

## 评分

四维键：`recall` 识记、`understanding` 理解、`application` 应用、`transfer` 迁移。各维 0=有证据显示尚不会；1=部分正确或仍需关键帮助；2=独立完成基本要求；3=独立完成且解释条件、边界或变式。评分必须对应题目所测维度，不能一题正确就给四维满分。使用实质性提示或看过答案的证据标 `assisted: true`，最高记 1 分；可另出新题独立复测。

档案每条 evidence 记录 `id`、`node`、`dimension`、`score`、`assisted`、`on`（用户时区日期）、`prompt`、`answer`、`feedback`。日期 YYYY-MM-DD。`answer` 应为用户实际作答或经确认的忠实摘要，保存前避免不必要的个人信息。模板无学习记录，不表示预先掌握。

V0.6 挑战工具另写可选字符串 `question_id`，用于识别已入档旧题；现有 V0.5 档案仍可读取，不需要填造此字段。逐题操作见 [挑战会话操作](challenge.md)。

维度取按日期排序的最新证据；同日按录入顺序。未测为 null；总分只有四维齐全才计算（满分 12）。四维均 ≥2 为当前达标。脚本不自动给角色等级、奖励或“熟练概率”。知识覆盖率若使用，必须定义分母，并把已测覆盖与达标覆盖分开。

## 复习策略

1、3、7、14、30 天只是可解释的教学启发式，未经个人实验验证。首条证据安排次日复习；只有到期或逾期、独立的迁移答题 ≥2 才延长一档；失败、实质提示或看答案会将间隔重置到 1 天。提前独立答对只加证据，不延长；当天重复答题不得重复进阶。其他维度的新成功证据不推动迁移复习档位。

日期计算基于明确传入的日期；不要依赖服务器时区或捏造现在日期。它只是下次建议，不会设置通知或后台任务。`due` 不会自动修改档案。

## 可选 CLI（Python 3.10+，仅标准库）

在技能根目录执行，路径可替换为绝对路径：

```powershell
python scripts/learning_tool.py validate assets/knowledge-graph.json
python scripts/learning_tool.py init --out my-profile.json
python scripts/learning_tool.py plan --graph assets/knowledge-graph.json --profile my-profile.json --target pareto
python scripts/learning_tool.py record --graph assets/knowledge-graph.json --profile my-profile.json --event event.json
python scripts/learning_tool.py due --profile my-profile.json --on 2026-11-28
```

`event.json` 使用上述 evidence 字段。`record` 校验成功后原子替换档案；ID 重复、未来于查询日的记录查询、倒序追加、未知知识点、空作答、非法分值或日期都会报错。`init` 拒绝覆盖现有文件。手改文件后用 `validate` 复核。归档前复制自己的档案；示例目录内不放真实进度。

```powershell
python scripts/learning_tool.py validate assets/knowledge-graph.json --profile my-profile.json
```

历史 V0.4 JSON 的实际字段未知：不要宣称自动兼容。若用户提供旧档案，先读取实际格式，保留原文件，仅将有作答依据的字段转换到独立新文件；不明分数和日期保留为待确认材料，不自动填造。
