# 海斗助手 · 海克斯大乱斗

**[下载 Windows x64 便携版](https://github.com/wangz35/Haidou/releases/latest/download/Haidou-Windows-x64.zip)** · [版本记录与校验值](https://github.com/wangz35/Haidou/releases) · [从源码运行](#从源码运行)

完整解压后，先双击 `preview-four.cmd` 查看离线示例。关闭预览后，双击 `Haidou.exe` 启动助手。无需安装 Python。

Windows 只读悬浮窗。选人时看自己、队友与备选英雄的总体胜率，判断阵容缺什么。点助手里的备选头像可以试算更换后的阵容。点「看出装」查看本人英雄前三件成装的购买顺序。

![亚索的选人分析与备选英雄](preview-draft.png)

进入对局后自动切回海克斯和出装面板。首次启动固定为**三卡**。出现四个选项时，点悬浮窗顶栏的**四卡**，或按 **Shift + F6** 切换。助手会记住你的选择，只在选定的卡位内自动识别。选定海克斯后，按 **Ctrl + F1 至 F4** 标记从左数对应的卡片，或点悬浮窗里的卡片。程序只更新助手自己的标记，不会替你在游戏中选择。

![四卡模式，第二张推荐，第四张已标记](preview-four.png)

![纳亚菲利标记命运之武器后的离线预览](preview.png)

**先看「同局装备对照」，再看「英雄通用」。** 标记海克斯后，装备栏比较同一英雄使用这个海克斯时，出某件装备与未出该件的胜率。想选首件时，请比较同为第 1 件的候选。第 2 件、第 3 件有不同的购买条件，各行不能直接拼成一套出装。

例如，在 [ARAMKit 的纳亚菲利 16.24 样本](https://data.aramkit.com/data/16.24-20261220-90cf685f75ee/stats/all/champion-details/950.json)中，标记“命运之武器”后，首件出无穷饥渴的胜率比首件没出它的对照组高 **5.41 个百分点**。对照组可能在其他位置出过这件装备。

| 同英雄、同海克斯 | 搭配场次 | 搭配胜率 | 对照胜率 | 差值（百分点） |
| --- | ---: | ---: | ---: | ---: |
| 第一件无穷饥渴 | 58,917 | 53.36% | 47.95% | +5.41 |
| 第二件狂妄 | 44,915 | 53.15% | 49.30% | +3.85 |

搭配场次仅统计出该件的对局。数据源没有明确提供对照组场次。若标为“不限”，对照组指整局未出该件的样本。正负差值表示样本中的胜率差，不代表装备能给个人带来等额提升。

下方“英雄通用”未限定所选海克斯。例如无穷饥渴 → 狂妄 → 死亡之舞这条路线为 53.82%，共 14,400 场。目前没有限定单个海克斯的完整三件顺序联合数据，也没有明确标识第四件的组合数据。

记录反映同局关联，不能确认拿到海克斯与买装备的时间先后。完成三件的统计会排除没来得及完成的对局，顺风局也可能更容易完装。详见 [ARAMKit 的出装统计说明](https://aramkit.com/en-US/blog/reading-builds)。

> [Riot 开发者政策](https://developer.riotgames.com/docs/lol#game-policy)明确将显示海克斯胜率的网站、应用和悬浮窗列入不获批准的用途。本项目未经 Riot 认可。只读运行不等于符合平台规则，使用或发布前请注意该限制。

## 直接启动

1. Windows 10/11 x64。完整解压到可写目录，打开 `Haidou` 文件夹，保留 `Haidou.exe`、`_internal`、`models` 和 `cache`。升级时先退出旧版助手，避免两个悬浮窗争用同一组快捷键。
2. 双击 `preview-four.cmd` 看四卡示例，第四张预先标记为“命运之武器”。`preview.cmd` 预览三卡，`preview-draft.cmd` 体验选人和试换。三个预览都离线运行，不连接游戏、不注册系统热键、不截图，可用鼠标点助手卡片。三卡和四卡预览均可点击顶栏切换卡数，不影响实战偏好。关闭预览后再启用实时版。
3. 将游戏设为**无边框窗口**或窗口模式，使用简中或繁中标题。独占全屏可能挡住悬浮窗或使截图失败。启动英雄联盟客户端，再双击 `Haidou.exe`。提前开助手也可以，程序会等待客户端。
4. 进入海克斯大乱斗。选人时自动显示我方五人及客户端提供的备选英雄，尚未分配时可显示预选意向。对局中保持游戏在前台，按实际选项数量选择“三卡”或“四卡”。卡片从左到右对应屏幕卡位，漏读和切换对局都不会改变卡数。若没有读到标题，等卡片展开后按 **F6** 重扫。
5. 拖动空白处移动窗口。建议贴屏幕侧边，避开海克斯标题。点右上角 × 退出并释放全局热键。

优先用普通权限启动。如果客户端以管理员身份运行且权限差异导致找不到 lockfile、截图或注册热键失败，再考虑用同等权限运行助手。无需关闭游戏安全组件。窗口设置了置顶和不激活标志，鼠标点到悬浮窗区域会由悬浮窗处理。

| 操作 | 效果 |
| --- | --- |
| 选人时点备选卡片 | 只把本人位置临时换成该英雄进行试算。再点一次取消。实际阵容或备选列表变化时自动取消 |
| 备选英雄 / 全英雄 | 切换备选池与所有英雄的榜单。用 ‹ / › 翻页，全英雄榜不参与试换 |
| 看出装 / 阵容 | 在选人时查看本人英雄出装，或返回阵容分析 |
| Ctrl + F1 / F2 / F3 / F4 | 从左到右标记第 1 / 2 / 3 / 4 张卡。Ctrl + F4 只在四卡布局下注册。也可直接点助手里的卡片 |
| Ctrl + F6 | 取消标记，也可点“清除” |
| 联动栏 ‹ / › | 有超过三条记录时翻页。切换英雄或海克斯会回到第一页 |
| 出装位按钮 | 超过三条且有多种出装位时，点“首件 / 二件 / 三件 / 不限”筛选，点“全部”恢复 |
| 顶栏“三卡 / 四卡”或 Shift + F6 | 手动切换卡数，收起时也能切换。切换后清空旧卡位并在对局中重新识别，保留已标记的海克斯。选人时停用 |
| F6 | 按当前卡数重扫一次，绕过选择界面检测，仍仅截取前台对局窗口。选人时停用 |
| F7 | 刷新当前阶段、本人英雄、我方阵容及备选。检测到选人时同时展开窗口并返回阵容页 |
| F8 | 收为一行或展开。选人时保留英雄胜率和主要短板，游戏内保留推荐卡位 |
| Shift + F8 / 双击标题栏 | 重置位置，Shift + F8 也会展开窗口 |
| 底部按键 | 选人时为 F7、F8，游戏内为 F6 至 F8。热键被其他程序占用时可点按 |

**推荐会自动出现，查指定卡的装备才需要标记。** `best_slot()` 对所有已识别、达标的候选一起比较。四卡预览中助手推荐第 2 张，玩家标记第 4 张，出装栏随第 4 张更新。预览中预设的绿色标记来自 `--pin 3081`。

[Live Client 公开文档](https://developer.riotgames.com/docs/lol#live-client-data-api)未列出可确认本人已选海克斯的字段。助手不会根据悬停或选择面板消失猜测选择结果。面板关闭后，最近一轮候选保留约 12 秒供标记。一次只追踪一个海克斯，标记会保留至下一次指定、手动清除、英雄更换或退出对局。无对应数据时仅显示英雄通用榜。预览中可点卡片更换标记。

## WeGame 选人连接与排查

**正常双击 Haidou.exe，选人时让英雄联盟客户端保持在前台。** 如果助手只剩一行，按 **F7** 刷新并展开阵容，或用 **F8** 切换展开状态。找不到窗口时按 **Shift + F8**。离线预览不会连接游戏，也不注册这些全局按键。

部分安装的 LeagueClient 正在运行，但 `lockfile` 长度为零，没有可供 LCU 使用的连接信息。此时无需修改、替换或发送该文件。助手优先读取本机 LCU 和对局中的 2999 接口。两者都没有提供当前阶段时，才会通过前台 LeagueClient 窗口画面识别选人。进入对局后继续使用 Live Client 和原有三卡、四卡识别。

| 看到的状态 | 含义与操作 |
| --- | --- |
| 等待客户端 / 客户端连接文件为空 | 打开真正的英雄联盟客户端并切到前台，保持选人页可见，按 F7 刷新。只有 WeGame 启动器时无法识别 |
| 客户端已识别 · 等待选人 | 已找到窗口，当前画面尚未满足选人条件。请让选人页完整显示，避免其他窗口遮挡我方头像和上方可用栏 |
| 选人中 · 屏幕识别 | 画面识别已生效。头像不清晰的槽位保持空白，金色称号和中央英雄称号都不能确定本人时不推荐换人 |
| 队列未确认 | 识别出选人布局，但不能确认模式。仅展示参考数据，不推荐换人 |
| 选人画面不可读 / 选人读图失败 | 确认客户端在前台且未最小化，检查显示权限、随包模型与图标，再按 F7 |

画面识别只在匹配客户端进程、窗口类型与约 16:9 客户区时启用。仅截取左侧队伍栏、顶部备选栏、中央英雄称号和右下模式名称四个区域。头像与本地 `cache/icons/champion` 模板对照，选中称号用颜色判断，模式名和必要时的中央称号由离线 OCR 读取。不解析召唤师昵称或聊天，不保存或上传截图。切换前台窗口会停止识别并丢弃未完成的画面。较大布局变化、遮挡和特殊头像可能导致漏识别，以客户端实际显示为准。

## 选人时怎么看

选人阶段约每秒从本机客户端更新阵容，队友换人也会刷新。助手按 [Riot 队列列表](https://static.developer.riotgames.com/docs/lol/queues.json) 中的海克斯大乱斗队列 2400 显示选人分析。已知为其他队列时不展示该面板。队列未知只作参考。五人未齐、英雄不明或名单重复时等待客户端更新。画面上的“预”代表预选，含预选时不推荐换人。

**总体胜率**来自 [ARAMKit 16.24 全分段英雄榜](https://data.aramkit.com/data/16.24-20261220-90cf685f75ee/stats/all/champion-rankings.json) 的 `rows[].winRate` 和 `sampleCount`。这是该英雄在这批海克斯大乱斗样本中的表现，与个人战绩、特定海克斯、装备或特定队友无关。[榜单说明](https://aramkit.com/en-US/blog/reading-rankings)介绍了这些数据的适用范围。全榜按胜率降序，同胜率按场次降序，再按 ID 升序。只有全员同源且各自至少 400 场才显示总排名。全部英雄的出场数须与来源提供的总对局数的十倍相符。整榜不可用时尝试同补丁 aramgg 的英雄统计，缺场次标为“场次未知”，不借用另一来源的分母。

**阵容提示**采用下列可核对的经验规则。定位来自 aramgg，场均数据来自同一份 ARAMKit 快照的 [英雄详情](https://data.aramkit.com/data/16.24-20261220-90cf685f75ee/stats/all/champion-details/157.json) 中的 `champion.stats`。缺少指标时保留未知。不会平均五名英雄的胜率，也不计算这局的获胜概率。

| 维度 | 判断方式 |
| --- | --- |
| 前排 | 首要定位为坦克的英雄计为主坦。零个提示缺前排，一个提示压力集中。未考虑战士临时出肉等打法 |
| 射手 | 任一定位为射手即计入。没有射手时提醒关注持续输出 |
| 控场 | 场均控制对手时间 `timeCcingOthers` 至少 35 秒计入。该量不区分硬控和减速，也不代表能否先手 |
| 保护 | 场均对队友治疗与护盾之和至少 3,000 计入，不覆盖全部保护技能 |
| 伤害 | 分别累加五人的场均对英雄物理、魔法、真实伤害，再除以三类之和。物理或魔法占比低于 25% 时提示偏低 |

只比较客户端提供的备选英雄。剔除已在场、重复以及被明确标记为不可用的候选。部分客户端不提供所有权或锁定状态，请以游戏内实际可换状态为准。助手只替换本人位置重算。若能补足短板且不新增短板，先按短板在面板的优先顺序，再看能补足几项和候选英雄自身的总体胜率。试换不会改变上面的本人英雄和下方实际五人名单。指标不全、未确认本人位置或队列时不高亮换人建议。

随包预览只保存示例英雄 ID。己方是韦鲁斯、亚索、塔姆、莫甘娜、泽拉斯，备选为六位英雄，灰色的阿克尚未列入。16.24 样本中亚索为 59.34%（5,864,946 场），主坦仅塔姆。点斯卡纳试换后主坦变为两人，物理占比从 34.4% 降至 29.0%。这反映了阵容取舍，无法据此推算换人带来的胜率差。

## 游戏语言与识别

悬浮窗固定显示简体中文。系统仍能识别简体和繁体游戏标题。比如识别到台服的“命定武器”时，界面显示同一 ID 的“命运之武器”。无法匹配的卡片保留 OCR 原文。Live Client 可用英雄内部代号、简繁中文名或称号对应同一英雄。

台服识别别名来自 [aramgg 同版本资源](https://data.dtodo.cn/api/client/v1/config?locale=zh-TW)，按主快照版本校验后缓存到 `cache/<版本>/zh-TW.json`。识别别名不影响胜率、场次、排名和出装数据。别名缺失时继续使用简体名称识别。

## 从源码运行

推荐 Windows x64、Python **3.12**。代码使用 Python 3.11+，较新的 Python 版本还需对应的 Qt、OpenCV、ONNX Runtime 二进制包。选用 **PySide6**，便于在同一进程内使用 Qt 定时器和信号、Windows 原生窗口样式与热键，并直接接入 Python 的离线 OCR。无需浏览器运行时或 GPU。

Git 仓库包含 OCR 模型。虚拟环境和统计缓存需要在本地创建，首次同步需要联网。若需离线使用，请下载带快照的便携版。克隆仓库后，在项目根目录打开 PowerShell 运行以下命令。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py --sync
.\.venv\Scripts\python.exe main.py --offline --preview 950 --pin 3081
```

若已安装 uv，也可以用下面两条命令创建环境和安装依赖。uv 默认创建的环境可能不含 pip。

```powershell
uv venv --python 3.12
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
```

关闭预览，双击项目根目录的 `run.cmd` 或执行第一行启动实时模式。其余各行是单独运行的可选模式。

```powershell
.\.venv\Scripts\python.exe main.py
.\.venv\Scripts\python.exe main.py --lockfile "D:\Riot Games\League of Legends\lockfile"
.\.venv\Scripts\python.exe main.py --offline
.\.venv\Scripts\python.exe main.py --preview-draft
.\.venv\Scripts\python.exe main.py --preview-draft --save-preview ".\draft.png"
.\.venv\Scripts\python.exe main.py --draft-image ".\选人.png" --save-preview ".\选人分析.png"
.\.venv\Scripts\python.exe main.py --offline --preview 950 --cards 4 --pin 3081
.\.venv\Scripts\python.exe main.py --offline --preview 1 --image ".\game.png"
.\.venv\Scripts\python.exe main.py --offline --preview 1 --save-preview ".\check.png"
```

- `--lockfile` 接收实际文件路径。自动查找会检查 LeagueClient 或 LeagueClientUx 的可执行文件目录，以及本地 RiotClientInstalls.json 所列的 LeagueClient 安装目录，支持客户端重启后口令和端口轮换。不会读取进程命令行或其他服务的凭据。
- `--draft-image` 用一张完整选人客户区截图离线重放屏幕识别，可搭配 `--save-preview`。与固定阵容示例 `--preview-draft` 互斥。这个模式只从图片识别英雄，缺失的位置留空。
- `--sync` 预取全部英雄及图标、ARAMKit 同补丁全局榜、英雄榜和有序出装。ARAMKit 英雄详情以串行请求下载，每次间隔至少 2.5 秒。缺少完整缓存时可能需要十几分钟，再次运行会复用同版本数据。便携包中的快照可直接使用。默认启动检查版本，缺少新版本指标时按需读取本人、我方和备选的静态英雄详情。
- `--preview-draft` 使用示例阵容并强制离线，可搭配 `--save-preview`。它与 `--preview`、`--pin`、`--image`、`--sync` 互斥。
- 实时模式通过 QSettings 的 `Haidou/MayhemOverlay` 保存 `cardCount`，首次默认三卡。`--cards 4` 或 `--cards 3` 只指定本次启动的初始卡数，随后仍可手动切换。离线预览不读写实际卡数偏好。用 `.\Haidou.exe --offline --preview 950 --cards 4 --image "你的截图.png"` 重放四卡客户区截图，三卡截图用 `--cards 3`。
- `--preview 950 --pin 3081` 以英雄 ID 与海克斯 ID 指定示例。用 `--offline --preview 21 --pin 3081` 查看厄运小姐的八种首件，或用 `--offline --preview 236 --pin 2055` 查看卢锡安“多重射击”的出装位筛选。`--pin` 与 `--image` 互斥。

- `--offline` 禁止公网访问，仍可通过本机回环读 LCU / Live。若某英雄未缓存，其出装和适配会提示缺失。
- `--preview <英雄ID>` 不轮询客户端。带 `--image` 时改用本地完整游戏客户区图片运行同一套检测和 OCR。带 `--save-preview` 时把悬浮窗渲染为 PNG 后退出。示例图不会成为实战数据。便携版可将命令中的 Python 和 `main.py` 一起换成 `.\Haidou.exe`。

## 怎么看海克斯卡片

- **上半区**显示英雄胜率、该英雄选择该海克斯的场次、英雄同品质位次和可选的 S/A。比如 `#1/43` 表示同补丁下这个英雄有 43 条同品质、样本达标的可用记录，当前海克斯排第一。
- **下半区**给出全局胜率、全局场次和全局同品质位次。全局位次覆盖该品质中所有启用且有有效胜率的条目，仅用于参考。没有英雄数据时，主数字改标“全局胜率”，英雄区显示无数据，不给英雄评级。
- 仅在英雄自己的场次已知且 **≥ 400** 时，才允许进入英雄评级榜。已知全局样本若低于 400，也会否决评级。低于阈值显示“样本不足”，未知的英雄样本显示“样本未知”。全局样本未知时，仅依据可验证的英雄场次评英雄榜。两类场次不能互相补齐。
- 先按白银、黄金、棱彩分组，再在各组按胜率从高到低排序。同胜率按海克斯 ID 升序。第 1–10 名为金色 S，第 11–20 名为蓝色 A，之后不显示字母。低样本和缺失样本不占评级名额。推荐优先取英雄位次靠前者，同位次看英雄胜率，再按卡位顺序。
- `rank_global()` 是可单测的全局样本门槛与评级函数。界面仅展示全局参考位次，实际 S/A 只来自英雄榜。不会把接口的 `tier`、`top_champions` 或跨品质 `rank` 直接转成字母。
- 英雄胜率取自 aramgg 英雄详情的 `augments[].stats` 或该英雄明确的记录，检查 `winRateGamePatch` 并排除旧补丁。全局榜优先使用来源一致且覆盖所有启用海克斯的 ARAMKit `all`。缺少整榜时回退原有 iesdev / aramgg 字段，缺失场次显示未知。英雄样本与全局样本独立。全局表示该数据集的全英雄汇总，不表示所有服务器的完整对局。
- 绿色边框和“已标”对应玩家标记。金色或蓝色推荐边框只依据达标英雄适配位次。推荐排序不会替玩家确认海克斯。

## 接口核验与计算口径

本次本地数据是 aramgg **16.24.5** 和 [ARAMKit 全分段数据](https://aramkit.com/en-US) **16.24**（2026-12-20 统计）。主目录含 173 位英雄、235 个海克斯、302 件物品。逐一核验了全部英雄的五条前三件路线及所有海克斯全局样本。当前有 1,524 个英雄与海克斯的配对具备至少一条达到 400 场的单件联动，未覆盖所有可能的组合。

- [aramgg 公开字段说明](https://data.dtodo.cn/api/v1/zh-CN/docs/cf-data-api.md)与实际记录一致。173 份英雄详情中 4,320 条物品记录的 `averageIndex` 均为空，519 个 `coreItems` 组都是按出装率选出的单件，`fullItems` 和 `itemExtensions` 为空。不能把前三条当作有序购买路径。
- [iesdev 全局接口](https://data.v2.iesdev.com/api/v1/query_objects/prod/lol/aram_mayhem_augments)实测 433 行，统计只有 `tier` 和 `top_champions`。未发现有公开依据、能恢复场次数值的查询参数。[英雄接口的 champion_id 示例](https://data.v2.iesdev.com/api/v1/query_objects/prod/lol/aram_mayhem_champion?champion_id=1)含命运之武器的候选，缺少胜率和分母。普通 ARAM 队列 450 不参与海克斯大乱斗队列 2400 的统计。
- 补充数据来自 [ARAMKit](https://aramkit.com/en-US)，按[使用条款](https://aramkit.com/en-US/terms)标注来源。[版本索引](https://data.aramkit.com/data/versions.json)中精确匹配补丁的 `dataPath` 指向 `stats/all/`。从[海克斯全局榜](https://data.aramkit.com/data/16.24-20261220-90cf685f75ee/stats/all/augment-rankings.json)的 `all[].id / sampleCount / winRate` 取一对数值。235 个有效 ID 与 aramgg 全部对应，不逐英雄求和，不把各阶段相加。
- [英雄详情示例](https://data.aramkit.com/data/16.24-20261220-90cf685f75ee/stats/all/champion-details/1.json)按英雄 ID 加载。所有出装都只用 `unfiltered`，避免重复计算同一批样本。按 `dataPath` 独立缓存。相同补丁也可能重发快照，不跨快照复用英雄路线。底栏同时显示主数据写入时间和 ARAMKit 数据日期，失败时标注旧缓存或不可用。

### 前三件、首件和联动

1. **英雄通用路线**来自 `builds.unfiltered.archetypes[].profiles[].routes[]`。每条只读取其本身的 `purchaseOrder`、`winRate` 和 `sampleCount`。只比较三个不同成装且至少 400 场的明确顺序。相同顺序有重复时保留分母更大的一条，按胜率降序取前五，同胜率优先样本多的路线。最高胜率仅限来源公布的达标候选。出装方向来自首条路线的流派或装备属性。
2. **首件单项**来自 `items.unfiltered.slots["1"]`。剔除鞋、组件、任务奖励和不足 400 场的项，再按胜率取第一。出装率为该槽位的来源数值。首件单项与完成三件的分母不同，所以首件单项最高者可能与第一条路线的首件不同。想照套装购买时，按通用榜同一行从左向右看。
3. **单件联动**来自 `items.unfiltered.all[].augmentSpecific[]` 中无位次的联合行，以及 `items.unfiltered.slots["1".."3"]` 中明确标出一致 `slot` 的联合行。同英雄、同海克斯、同装备、同位次只取一条。优先列搭配场次至少 400 的项，再按搭配胜率降序，每页三条。低样本显示灰色数值和“样本不足”。单件数据不会用于推算整条路线。
   - 搭配胜率与搭配场次取同一条联合记录的 `winRate` 和 `sampleCount`。对照胜率取其 `withoutItemWinRate`，固定英雄和海克斯，排除该位的目标装备。不同装备各有自己的对照组。比较两件装备时，优先看同位的搭配胜率和样本数。
   - 差值优先取 `synergyDelta`，乘 100 后以百分点显示。源值分别四舍五入，允许与两列直接相减相差 0.01 个百分点。仅当差值字段缺失且两项胜率完整时，才取两者之差。没有有效对照，或给出的差值与两列矛盾时，对应数值显示“—”。不使用换了海克斯的 `withoutAugmentWinRate`、`interaction`、英雄整体胜率或其他数据源填空。
   - 本版快照共核对 4,237 条成装联动，3,753 条达到 400 场。1,524 组英雄与海克斯配对中，1,031 组有达标且明确位次的数据，233 组有同一位次至少两件达标装备可比。没收录的装备胜率未知。
4. **为什么只展示前三件**　`itemSet` 是装备集合，`laterItems` 只表示后续买过，且同一局能贡献多个后续装备。例如卢锡安某条暴击路线有 1,587,193 场，其后续各装备场次合计 1,831,945，无法据此判定第四件。
5. **回退**　若 ARAMKit 英雄数据不可用，仍可处理 aramgg 将来提供的 `firstItems`、`position=1`、有序 `itemIds` 或 `itemExtensions` 完整条件前缀。四件和三件分别排序，优先完整四件。互斥分支按总胜场除以总场次计算，多分支缺少分母则不合并。只有独立单件或两两搭配时，仅显示单件榜。不会将独立胜率相乘或平均。
6. **装备中文名**来自本地 `items.json`。仅在 16.24 补充 [Riot 国际 Data Dragon 简中物品表](https://ddragon.leagueoflegends.com/cdn/16.24.1/data/zh_CN/item.json)中的阿塔玛的清算和花晓之剑，预存两张图标。优先用明确的成装标记，缺标记时排除鞋、消耗品、起始装和组件，按价格与合成关系判定。未知 ID 和不可直接购买的任务奖励不作为常规成装推荐。

## OCR 与校准

便携包附带 [PaddleOCR PP-OCRv5 mobile 识别模型](https://huggingface.co/PaddlePaddle/PP-OCRv5_mobile_rec)，使用 [RapidAI 公布的 ONNX 文件与摘要](https://github.com/RapidAI/RapidOCR/blob/main/python/rapidocr/default_models.yaml)。首次识别时本地校验 SHA-256。模型不会在运行时下载。主模型读到中文且达到置信度门槛，但未匹配到条目时，才用原有 v4 模型重读该槽，要求置信度至少 0.85 且精确匹配唯一名称。缺少 v5 文件时沿用 v4，繁体标题可能漏字。模型来源与许可在 `models` 目录。

RapidOCR 使用随 Python 包提供的 ONNX 模型，在 CPU 上离线识别。进入对局后，每轮先用亮字、暗背景和跨卡标题对齐检测选择界面。至少两个卡位存在同高候选时，才在每个槽位内独立取行推理。以每 750 毫秒开始一轮为目标，上一轮完成后至少留 120 毫秒。只有一个 OCR 工作线程，重复按 F6 最多合并为一次待执行的手动识别。

默认定位以 2560 × 1440 为基准。三卡标题中心约为 `(850,620)`、`(1280,620)`、`(1710,620)`，尝试 430、475 像素的中心间距。四卡初始中心约为 `(635,620)`、`(1065,620)`、`(1495,620)`、`(1925,620)`，尝试 300、340、385、430、480 像素的中心间距。各框随客户区高度和中心缩放，兼顾超宽屏。间距搜索始终限定在你选定的卡数内。

每轮仅截取一次候选框外接区域。先比较各卡位亮字行的高度、对齐程度和居中位置，降低亮图标对暗金色标题的干扰。整排未匹配时，尝试另一排对齐的文字。未自定义该组区域时，按 F6 还可在未匹配时逐格重读窄标题带，位置参考[公开窗口布局](https://github.com/Nyx0ra/lol-aram-mayhem-hextech-helper/blob/main/scripts/window_layout.py)。识别结果做 Unicode 规范化、去空白和模糊匹配，有歧义时保留原文。

只读到部分标题时，空槽保留原位。例如 `已匹配 3/4` 仍保留四格，若第 2 张缺字，第 3、4 张保持原位。整排为空时，会区分等待前台游戏窗口、画面全黑、未读到标题、OCR 失败等情况并提示处理方法。实际游戏的 UI 缩放、字体、亮度和特效仍可能影响定位。

若位置不符，可用自己的游戏客户区截图测量每个**独立标题框**。将 `roi.example.json` 复制成与 `main.py` 或 `Haidou.exe` 同目录的 `roi.json`，按从左到右的顺序调整，重启生效。也可传入 `--roi 文件路径`。每一行按 `[左边距/窗口宽, 上边距/窗口高, 框宽/窗口宽, 框高/窗口高]` 填写，同组内各框不能重叠。可只配置其中一组。旧版直接保存三个框的列表依然有效，四卡使用默认搜索框。删除自定义文件可恢复默认搜索窗。

```json
{
  "3": [
    [0.25, 0.395, 0.16, 0.07],
    [0.42, 0.395, 0.16, 0.07],
    [0.59, 0.395, 0.16, 0.07]
  ],
  "4": [
    [0.170, 0.395, 0.156, 0.07],
    [0.338, 0.395, 0.156, 0.07],
    [0.506, 0.395, 0.156, 0.07],
    [0.674, 0.395, 0.156, 0.07]
  ]
}
```

## 数据与连接

- [aramgg 公开 config](https://data.dtodo.cn/api/client/v1/config) 提供 `dataVersion`。程序通过 `/api/client/v1/data/<dataVersion>/` 读取 `augments.json`、`champions.json`、`items.json` 和 `champions/<id>.json`。批量预取会读取同版本 manifest 公布的英雄分片。运行时图标只请求该来源在 `iconUrl` 明示的 `cdn.dtodo.cn/hextech/` 英雄、物品 PNG，缺图时以文字占位。展示名称不发网络请求。
- [iesdev 海克斯公开统计](https://data.v2.iesdev.com/api/v1/query_objects/prod/lol/aram_mayhem_augments) 按同补丁的 `augment_id` 关联，取最新 `dt` 记录。解析 `stats.win_rate`、`stats.num_games`、`stats.pick_rate`、`stats.tier` 和 `augment_stage_stats`。没有字段时保留空值。胜率和出装率均以 0 到 1 的小数解析。
- 启动先读本地快照，再后台查版本。正常每 30 分钟复查，主源失败约 1 分钟后重试。新版的三个索引全部校验通过后原子切换 `current.json`。英雄详情按版本独立存储。主源不可用时明确显示“旧缓存”或“无缓存”，补充源失败时显示统计状态。底栏更新时刻为本地主快照写入时间，不代表样本采集日期。
- LCU 从 lockfile 获取本机 HTTPS 端口与临时凭据，只用 GET 读取 `/lol-gameflow/v1/gameflow-phase` 与 `/lol-champ-select/v1/session`。通过 `myTeam`、`localPlayerCellId` 和 `benchChampions` 确定我方英雄、本人位置和备选。若缺队列信息，再读 `/lol-gameflow/v1/session`。LCU 正常时选人不截图。不记录玩家身份，不分析敌方阵容。
- 对局中每约两秒读取 [Live Client Data API](https://developer.riotgames.com/docs/lol#live-client-data-api) 的 `https://127.0.0.1:2999/liveclientdata/allgamedata`。按 Riot ID 或唯一玩家名找本人，再取英雄 ID 或用离线别名、中文名及称号映射。仅本机回环接口适配自签名证书，公网接口保持 TLS 证书校验。
- 窗口位置由 Qt QSettings 存在当前用户配置 `Haidou/MayhemOverlay` 中。截图在内存处理，程序不会上传截图、对局数据、玩家身份或客户端密钥。无 op.gg、其他国服数据接口或云 OCR 依赖。

## 项目树与职责

```text
.
├── main.py                      启动参数、后台任务、阶段切换、OCR 节流
├── data_fetcher.py              aramgg、iesdev、分版 JSON 与图标缓存
├── aramkit.py                   ARAMKit 版本、英雄统计、全局榜、三件顺序与联动缓存
├── draft_analyzer.py            英雄榜、我方阵容、伤害占比和备选替换计算
├── draft_panel.py               选人面板、试换与全英雄翻页
├── draft_screen.py              选人前台检测、区域截图、模式识别与只读回退
├── draft_team.py                五名我方英雄的头像和本人金色称号匹配
├── draft_bench.py               备选区格子定位、头像比对、灰色候选过滤
├── language_store.py            同版本台服译名校验、缓存及 OCR 别名
├── augment_ranker.py            品质分榜、英雄适配、全局参考、评级和高亮
├── build_analyzer.py            成装过滤、首件、条件聚合与单件回退
├── lcu_bridge.py                LCU / Live 本人匹配、选人队列、我方和备选、重连
├── ocr_engine.py                前台客户区截图、标题定位、RapidOCR 与匹配
├── overlay.py                   三卡、四卡、出装栏、热键、拖动、位置持久化
├── requirements.txt             运行依赖
├── run.cmd                      启动源码或同目录便携版
├── preview.cmd                  离线纳亚菲利与命运之武器联动预览
├── preview-draft.cmd            离线选人预览
├── preview-draft.png            以缓存数据渲染的亚索选人示例
├── preview-four.cmd             离线四卡与标记预览
├── preview-four.png             以缓存数据渲染的四卡示例
├── models/
│   ├── ch_PP-OCRv5_rec_mobile.onnx   简繁中文本行识别模型
│   ├── LICENSE.txt              模型 Apache 2.0 许可
│   └── NOTICE.txt               模型来源及校验值
├── roi.example.json             可选的标题框配置样例
├── preview.png                  以缓存数据渲染的窗口预览
├── package.ps1                  用 PyInstaller 创建 Windows 便携目录
├── README.md                    本说明
├── .gitattributes               固定脚本换行并保留二进制文件
├── .gitignore                   排除环境、本机配置、缓存与构建产物
├── tests/
│   ├── test_app.py              Qt、热键动作、过期任务、慢帧及退出
│   ├── test_aramkit.py          版本切换、快照隔离、限流、组合数据保真
│   ├── test_data_fetcher.py     模拟接口、原子更新与失败回退
│   ├── test_augment_ranker.py   样本和等级边界、分组及分离两种排名
│   ├── test_build_analyzer.py   条件前缀、加权、去重和无数据场景
│   ├── test_draft_analyzer.py   英雄排名、阵容规则、缺数据、试换代价和推荐边界
│   ├── test_draft_panel.py      离线选人、翻页、试换、队友更新和游戏切换
│   ├── test_draft_screen.py     前台窗口限制、选人模式、切屏与连接恢复
│   ├── test_draft_team.py       己方头像、缺槽、选中颜色和低置信度
│   ├── test_draft_bench.py      备选格子、位置偏移与不可用英雄
│   ├── test_lcu_bridge.py       本机请求、英雄匹配与断线
│   ├── test_language_store.py   译名来源、缓存完整性、别名冲突
│   ├── test_localization.py     简体界面、热键、识别别名和标记保持
│   ├── test_ocr_engine.py       独立卡位、缺槽、匹配和本地模型
│   ├── test_ocr_four.py         四卡遮挡、不同间距与双组校准
│   ├── test_ocr_realistic.py    暗色标题、亮图标、正文干扰和重扫
│   └── test_scan_status.py      识别状态和空槽提示
├── cache/                       本地数据，可用 --sync 重建
│   ├── aramkit/                 同补丁全局榜和按 dataPath 分开的英雄数据
│   │   └── champions-<快照>.json 全分段英雄胜率、场次与场均指标
│   ├── current.json             当前版本、补丁和更新时间
│   ├── <版本>/
│   │   ├── augments.json        中文正式名、品质及全局胜率
│   │   ├── champions.json       英雄身份索引
│   │   ├── items.json           本地物品中文名与合成关系
│   │   ├── zh-TW.json           台服识别别名缓存
│   │   ├── iesdev.json          当次补充统计
│   │   └── champions/<id>.json  该英雄的适配与出装记录
│   └── icons/{champion,item}/   头像和物品图标
└── release-manual/Haidou/       Windows 便携目录，含程序、依赖、模型和缓存
```

## 验证与构建

```powershell
uv pip install --python .venv\Scripts\python.exe pytest pillow pyinstaller
.\.venv\Scripts\python.exe -m pytest -q
.\package.ps1 -Output .\my-release
```

构建脚本使用独立目录，目标目录已存在时请换一个输出路径。未使用 uv 时，可在具有 pip 的虚拟环境中运行 `python -m pip install pytest pillow pyinstaller`。测试环境为 Windows x64、Python 3.12.15。使用 16.24.5 名称表、2560 × 1440 合成画面和 31 像素的微软雅黑及微软正黑体测试，简中和繁中各 235 个标题均匹配到正确 ID。手动卡数版本还在 1920 × 1080 和 2560 × 1440 的三卡、四卡合成画面中加入了亮图标、卡框、暗金色标题和正文，四组各 235 个简中名称均匹配成功。另有切换时旧任务延迟完成、偏好保存、超宽屏、缺卡及低置信度用例。尚未在真实游戏对局中验证字体、光效、坐标和窗口合成效果，合成图结果不代表实战识别率。

选人测试用模拟 LCU 会话检查了换人、空位、预选、不可用备选、断线、队列变化与选人结束。已用真实选人截图离线验证五人、本人位置、六名可用备选和模式名称，也验证了真实对局的 2999 连接。尚未在实时选人倒计时阶段验证截图回退。原始截图不随包分发。

## 免责声明

**本工具只读，不修改游戏。** 不读取或写入游戏内存，不注入，不模拟输入，不自动选海克斯、购买、交换英雄或代替玩家操作。所有推荐仅供参考，由玩家自行判断和操作。项目与 Riot Games 无隶属关系，也未获得其背书。使用或分发前请确认适用的游戏与第三方工具规则。
