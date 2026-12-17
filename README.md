<p align="center">
  <img src="assets/branding/promilia-helper.png" width="120" height="120" alt="蓝色星原助手头像">
</p>

<h1 align="center">蓝色星原助手 · Promilia Helper</h1>

<p align="center">《蓝色星原：旅谣》简体中文 PC 客户端的第三方日常助手。<br>勾选今天要做的任务，按顺序收家园、刷委托、领活跃奖励。</p>

<p align="center"><strong>脚本 QQ 交流群</strong> 1105531720</p>

<p align="center">
  <a href="https://www.bilibili.com/video/BV1v1mozREsu/">📺&nbsp;B&nbsp;站宣传视频</a>&emsp;
  <a href="#下载安装">📥&nbsp;下载安装</a>&emsp;
  <a href="#支持的任务">📋&nbsp;支持的任务</a>&emsp;
  <a href="#开始使用">🚀&nbsp;开始使用</a>&emsp;
  <a href="#问题反馈">💬&nbsp;问题反馈</a>
</p>

## 支持的任务

| 任务 | 助手能做什么 |
| --- | --- |
| 日常活跃与宝箱 | 领取已完成条目和可领取的活跃宝箱。活跃度未满 100 时在日志中提示。 |
| 家园中枢 | 收取建筑和牧场产出，并对奇波餐桌执行一键添加。 |
| 体力作战 | 支持首领挑战、基础材料和武备获取。可设置关卡、奖励倍率和挑战次数，也可打到体力不足。 |
| 往厄残影（周本） | 在「体力作战」里选择往厄残影。支持暗焰兽、双翼之舞和灾陨者，使用最高已三星通关难度的游戏内自动战斗。 |
| 奇波对决 | 支持地区挑战「燎焰」，可跟踪目标、补齐阵容并等待对决结算。 |
| 角色与奇波升级 | 为符合条件的角色使用基础材料，或给奇波喂食经验果。奇波首次喂食引导需手动完成，喂食前的等级上限可设为 1–19。 |
| 游戏登录 | 可连接已打开的游戏，或从指定程序、快捷方式启动。已有登录会话时可从标题页点击「开始旅程」。账号登录和验证由玩家完成。 |

## 下载安装

1. 准备 64 位 Windows 10 或 11、简体中文 PC 客户端，以及 64 位 Python 3.10 或更新版本。建议使用 Python 3.13，安装时保留 pip 和 Tcl/Tk，并启用 Python 启动器或加入 PATH。[下载 Windows 版 Python](https://www.python.org/downloads/windows/)
2. 有仓库访问权限的用户可在 GitHub 选择 **Code → Download ZIP**，将压缩包完整解压到可写目录。保留与 `start.cmd` 同级的整个 `assets/`，其中包含画面识别模板和委托名称识别模型。[下载源码 ZIP](https://github.com/moxinbaige/promilia-helper/archive/refs/heads/main.zip)
3. 首次双击 `start.cmd`，等待依赖安装到项目内的 `.venv/`。之后可双击 `打开星原日常助手.vbs`。想要带头像的 Windows 快捷方式，可双击 `Create-Shortcut.cmd`，然后把生成的「星原日常助手」快捷方式复制到桌面。移动项目文件夹后，重新生成一次快捷方式。

## 开始使用

1. 打开游戏并保持窗口未最小化。检测到多个候选窗口时，在助手里选择要操作的窗口。
2. 勾选任务，在右侧查看起始条件和设置，再点击「开始执行」。任务按列表顺序运行，结果会显示在实时日志中。首次可以先试「日常活跃与宝箱」。
3. 需要中途结束时，点击「停止」或按 `Ctrl+Shift+F12`。

助手支持常用 16:9 分辨率和 2560×1600 客户区。默认启用「操作时置前」，需要键鼠时会切到游戏窗口。取消勾选后可尝试后台输入，效果因游戏界面而异。出现「输入权限不足」时，可使用助手里的「以管理员身份重开」。

委托的游戏内自动战斗需要当前难度已三星通关。往厄残影按设定次数执行，同时检查本周剩余奖励次数和体力，每次奖励消耗 40 点体力。

## 问题反馈

卡住、漏领或任务提前结束时，打开日志旁的「错误反馈」，选中对应记录，填写复现过程并导出本地 ZIP。反馈时请附上出错任务、当时界面和游戏分辨率。分享前可以打开 ZIP 检查日志与截图，遮住账号信息。[提交 GitHub Issue](https://github.com/moxinbaige/promilia-helper/issues)

<details>
<summary>安装检查与命令行诊断</summary>

在项目目录打开 PowerShell。

```powershell
.\start.cmd validate
.\start.cmd tasks
.\start.cmd windows
.\start.cmd check --save .\game.png
.\start.cmd run --help
```

`validate` 校验任务和画面模板，`check` 只抓取画面并检查可识别的控件和任务入口。缺少模板或 OCR 文件时，请重新解压完整项目。更换电脑时由 `start.cmd` 重新创建本机的 `.venv/`。如果双击 VBS 没有窗口，请直接运行 `start.cmd` 查看提示。

</details>

## 开发贡献

- [asdl321](https://github.com/asdl321) 主导 Windows 桌面助手和每日任务自动化开发，完成界面、任务队列，以及活跃奖励、家园中枢、体力作战等功能。

## 许可证与致谢

本项目自有代码采用 [GNU General Public License v3.0](LICENSE)（`GPL-3.0-only`）。PP-OCRv5 模型按 Apache-2.0 提供，来源和校验值见[模型清单](assets/commission-ocr/manifest.json)，许可正文见[模型许可](assets/commission-ocr/LICENSE.txt)。

感谢 MAA、[ok-script](https://github.com/ok-oldking/ok-script)、[ok-horizon-walker](https://github.com/moxinbaige/ok-horizon-walker) 提供交互、画面识别与游戏流程方面的参考。

项目可以免费下载和使用，欢迎在 [GitHub](https://github.com/moxinbaige/promilia-helper) 点个 Star，或通过 [CNB 赞赏页](https://cnb.cool/moxinbaige/promilia-helper/-/blob/main/SPONSOR.md) 自愿支持。
