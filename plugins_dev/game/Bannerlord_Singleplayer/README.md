# Bannerlord_Singleplayer

骑马与砍杀2：霸主 单人模式 Mod 管理支持。

## 功能
- 自动检测游戏安装路径
- 解析 Mod 元数据
- 本地启动时先将当前 Mod 顺序写入 `LauncherData.xml`，再以该顺序直接启动游戏本体

Steam 启动按钮仍由 Steam 打开游戏启动器；要直接进入游戏并严格使用当前列表顺序，请使用本地启动按钮。

两种模式共用 [`../Bannerlord`](../Bannerlord) 中的源码。当前目录保留模式清单，打包时将共用源码纳入各自的独立插件包。
