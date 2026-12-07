# AmazingCultivationSimulator

了不起的修仙模拟器 Mod 管理支持。

## 功能
- 自动检测游戏安装路径
- 解析 Mod 的 info.json 元数据
- 从管理器或直接调用适配器启动游戏时，每次本地或 Steam 启动前应用一次 Mod 排序和启用状态
- 插件菜单「应用 Mod 排序到游戏」可单独应用，无需启动游戏
- 兼容游戏原生加密配置，保留全局进度、按键设置和其他非 Mod 数据

## 使用

1. 先在游戏内保存一次 Mod 设置，然后完全退出游戏。
2. 在管理器中扫描 Mod，设置启用列表及顺序。
3. 使用插件菜单「应用 Mod 排序到游戏」，或从管理器启动游戏。

默认更新 `游戏目录/saves/GlobalData.gsave`。如在管理器的游戏配置目录中
指定了包含 `GlobalData.gsave` 的目录或该文件本身，优先使用该配置。
仅保存管理器方案或拖动排序不会立即修改游戏文件。

每次实际修改前，将原文件完整备份到同目录的
`GlobalData.gsave.yhmm.bak`，再通过临时文件原子替换。连续应用相同设置不会
重复写入，也不会覆盖备份。恢复时完全退出游戏，把备份复制为 `GlobalData.gsave`。
这份备份包含上一次写入前的所有全局数据，恢复也会还原这些数据。

配置缺失、解密失败、格式不匹配、Mod 元数据损坏、游戏标识冲突或写入失败时，
应用会报错，管理器不会继续启动游戏。配置在写入期间发生变化也会中止。
Windows 下会检查游戏进程；使用 Proton/Wine 时检查 `/proc` 中的游戏命令行。
请在游戏完全退出后操作，避免游戏缓存覆盖外部修改。

## 格式兼容

适配本机验证过的 Unity/Mono 版游戏配置：`GlobalData.gsave` 为 Base64 编码的
AES-128-CBC / ZeroPadding 加密 JSON。密钥派生与
`Assembly-CSharp-firstpass.dll` 中的 `Assets.USecurity.AES` 一致。
`WorkShopInfos` 的键按照 `ModsMgr.GetMod` 使用的
`Name + Info.json.ID + 本地标记` 计算 Mono UTF-16 字符串哈希，保留大小写；
创意工坊目录名不能替代 `Info.json.ID`。`enble` 是游戏字段原有的拼写，
`sort` 按启用列表从零递增，游戏按升序加载。

只更新扫描到的 Mod；游戏内置创作条目及未扫描到的记录保持原样。
AES 实现随插件打包，仅依赖 Python 标准库和 SDK，无需额外安装 Python 包。
回归测试包含 FIPS-197 / NIST SP 800-38A 向量、配置保留及写入失败保护；
在真实配置副本上验证读写，不修改游戏主程序或程序集。

## 2.0.0

需要 SDK 2 和对应主程序。条目使用结构化 ModSource 描述来源；
Name、原生 ID 和来源共同生成新内部 ID，无来源后缀。同名不同作品分别显示，
可独立启用和排序。工坊项目通过 source.provider / source.item_id 获取和分享。

导出方案采用 format_version=2，保留可读名称、原生身份键和结构化来源。
旧方案、旧 ID 与旧备注不做自动转换，更新后请重新建立启用列表并导出方案。
