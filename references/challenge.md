# V0.6 逐题会话：从建议到真实作答证据

仅在用户需要挑战或保存进度时使用。普通讲解不必创建文件。工具是教学代理的本地辅助接口，教师题库和会话文件不是权限隔离的考试系统。

## 一轮如何进行

1. 用 `recommend` 查看目标路径内到期复习；没有到期项则在可推进节点内优先检查已证实的薄弱维度，再检查未评估维度。推进新内容时只选当前前置已达标的节点；已记录知识点的到期复习优先于路径推进。
2. 输出若是 `ask`，按 question_id 建立一次新会话；学生只看当前题。输出若是 `generate_question`，依节点目标与维度出新题，核验教师答案后加入题库再开始。它不表示用户全部达标。
3. 学生可提示、看答案、跳过、退出。本题会话在输出提示/答案前保存辅助标记；跳过与退出不产生分数，也不伪造作答。之后重新推荐可能仍推荐该未测知识点，尊重用户跳过意图，可改目标或结束。
4. 收到实际作答后，原样保存或使用经确认摘要，再 `submit`；不要让教学代理替用户写答案。`teacher` 此时才返回教师答案和量规，只供评卷。依据正确性与条件意识评分，提供具体反馈。
5. 用 `grade` 写入档案。未作答不能评分；实质提示或揭示后最高 1 分；提交后不能替换该答案；重复评分被拒绝。评分提交只修改档案，展示状态由档案中的 event 推导，避免两个文件部分写入导致重复评分。然后再运行 `recommend`。

所有示例命令在 skill 根目录运行；本机若遇到 site 编码问题，使用 `python -S -X utf8` 代替 `python`。选用独立文件名，不覆盖真实用户数据。

```powershell
python scripts/learning_tool.py init --out my-profile.json
python scripts/challenge_tool.py recommend --graph assets/knowledge-graph.json --profile my-profile.json --bank assets/challenge-bank.json --target pareto --on 2026-11-28
python scripts/challenge_tool.py start --graph assets/knowledge-graph.json --profile my-profile.json --bank assets/challenge-bank.json --question vector-1 --session session-01.json
python scripts/challenge_tool.py show --graph assets/knowledge-graph.json --profile my-profile.json --session session-01.json
```

学生请求提示才调用 `hint`；明确请求直接答案才调用 `reveal`。提交后无需再调用这两个命令，应根据已固定的作答给反馈。学生退出后仍可正常讲解。

学生自述在别处看过答案或已获实质帮助时，提交前用 `assist` 标记，不需要再次揭示答案；参数与 `show` 相同。不要因此把标记为辅助的旧题作为独立迁移证据。

```powershell
python scripts/challenge_tool.py hint --graph assets/knowledge-graph.json --profile my-profile.json --session session-01.json
python scripts/challenge_tool.py submit --graph assets/knowledge-graph.json --profile my-profile.json --session session-01.json --answer-file student-answer.txt --on 2026-11-28
python scripts/challenge_tool.py teacher --graph assets/knowledge-graph.json --profile my-profile.json --session session-01.json
python scripts/challenge_tool.py grade --graph assets/knowledge-graph.json --profile my-profile.json --session session-01.json --score 1 --feedback-file feedback.txt
```

上例使用过提示，因此即使后续答对也最多 1 分。不使用提示时，依据四维量规可评 0–3 分。`student-answer.txt` 和 `feedback.txt` 使用 UTF-8，前者为真实作答，后者须指出至少一个具体判断依据，不只是“很好”。

`skip` 或 `exit` 的参数与 `show` 相同。一个会话文件只处理一道题，下一题创建新文件。推荐不输出教师答案；show 不输出题库内部的 teacher/hint 字段；hint/reveal 只在对应请求时输出。

## 已知边界

工具检查状态和证据格式，不自动判断自然语言对错，不验证操作者是否忠实录入，也不能知道用户在其他窗口看过答案。已入档的同一题重做会标记为辅助，推荐会避免已入档题目；未入档会话之间不共享答案暴露历史。学习者说已见过答案时，也应标为辅助或另出新题；不要用重开会话绕过独立性要求。

四个核心节点（离散概率、期望、向量、帕累托）各有四维题目；方差、效用和机器学习目标仍需按请求生成题目。内置题不是无限随机题库。标准题本身的维度分类是教学约定，不能据一次短题推断整个学科能力。

单用户串行使用，保持会话关联同一份档案；不并发修改文件。日期来自用户时区，迟录历史答案若早于档案末条日期会被拒绝；不要为通过检查随意修改答题日期。需要整理历史记录时另建副本并按实际日期排序验证。
