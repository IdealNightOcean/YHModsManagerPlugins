# 群星（Stellaris）

适用于夜海泛用模组管理器 SDK 2 的游戏插件。Steam App ID 为 `281990`。

## 第三方模组

- 自动检测 Steam 游戏安装目录、创意工坊目录及《群星》用户数据目录。非 Steam 安装可以手动设置游戏目录。配置目录填包含 `dlc_load.json` 和 `mod` 的用户数据目录。
- 读取本地 `.mod` 注册文件、带 `descriptor.mod` 的模组目录和 ZIP，以及 Steam 创意工坊内容。解析模组标签、依赖和支持的游戏版本。
- 从管理器启动时，将当前方案的 `enabled_mods` 和 `disabled_dlcs` 一起写入 `dlc_load.json`。缺少注册文件时，插件会在用户数据的 `mod` 目录生成所需的 `.mod` 文件。
- 默认在保存方案和启动游戏时同步同名的本地播放集。「游戏插件 → Paradox 播放集同步」可以改为仅保存、仅启动或关闭。同步使用同一用户目录里由启动器初始化的 `launcher-v2.sqlite`，数据库提供播放集 DLC 表时会写入基于 `pops_id` 的 DLC 状态。
- 「MOD 配置 → 导出为 Paradox 播放集」生成官方启动器可导入的 JSON。它通过 Steam Workshop ID 和 Paradox Mods ID 识别模组。本地模组和 DLC 开关可以保存在管理器方案中，也可在同机的启动器数据库里同步。
- 「MOD 配置 → 导入 Paradox 播放集」读取官方 JSON 的名称、模组启用状态和顺序。管理器按平台和项目 ID 匹配已安装模组，缺失条目保留在方案中。

## 官方 DLC

从主窗口的「MOD 排序」左侧进入「官方 DLC」。把条目拖到另一栏、双击条目，或多选后点击启用、禁用。每栏按类别和名称排列。两个页面的保存按钮都会将 DLC 开关和 MOD 顺序写入当前方案。切换方案会恢复各自的设置，从管理器启动时才会应用到游戏。

选中 DLC 会在主程序的详情栏显示缩略图、类别、启用状态和简介。简介优先读取游戏本地化文件，附带官方内容页入口。[Paradox 附加内容目录](https://www.paradoxinteractive.com/games/stellaris/add-ons)

4.3.6 起，Utopia、Synthetic Dawn、Humanoids 和蛛形肖像已并入游戏本体，在窗口中标为「已并入本体」。[4.3.6 更新公告](https://steamcommunity.com/app/281990/eventcomments/839502025821567680) [蛛形肖像说明](https://store.steampowered.com/news/posts/?appids=281990&enddate=1778338899&feed=steam_community_announcements)
