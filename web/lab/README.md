# TroveDeck 工作台交互预览

这是独立的 Vue 设计样本，供比较布局、动效和需要人确认的操作。请先看[调研与改版建议](../../docs/product/UI_EXPLORATION.md)。预览使用合成数据，仅在内存保留当前状态。刷新重置。不要输入个人信息或真实凭据。

## 运行

在仓库根目录使用与 [Web 开发环境](../../docs/development/START_HERE.md) 相同的 Node 26 和已有依赖。新检出时先执行 `npm ci --prefix web`。

```sh
npm run build:lab --prefix web
npm test --prefix web
```

双击生成的 `web/lab/dist/index.html` 即可离线查看。也可以单独启动本机静态预览。

```sh
python3 -m http.server 18127 --bind 127.0.0.1 --directory web/lab/dist
```

打开 [本机预览](http://127.0.0.1:18127/)，修改源码后重新构建并刷新，停止静态服务用 Ctrl+C。构建不加载项目环境文件，禁用 Vite 公共目录，图标、插画、样式和脚本都内联在这一份 HTML 中。内容安全策略禁止页面发起连接。若本地文件环境不支持剪贴板，仍可选择文字复制。正式网页与移动端的构建入口不引用这里。

## 体验路线

| 入口 | 值得比较的细节 |
| --- | --- |
| [从头播放](http://127.0.0.1:18127/?play=1) | 观察两个只读工具并行、摘要折叠、引用定位和待办审批。点“允许一次”后打开待办，可勾选示例任务。 |
| [对比动效](http://127.0.0.1:18127/?demo=motion) | 选择绽放、星轨或声波。切换思考、调用和完成阶段，展开参数。选中后点“完成”，重播对话查看。 |
| [分栏](http://127.0.0.1:18127/?view=desk) | 左看执行过程，右看行程，展开对应来源核对原文。在窄窗口用“查看行程草稿”打开。 |
| [专注](http://127.0.0.1:18127/?view=quiet) | 通读正文，展开工具标签，点输入框内的“待确认”跳转。 |
| [订阅统计](http://127.0.0.1:18127/?case=ledger&view=desk&theme=dark) | 只读查询。展开某笔支出查看日期、分类、账本与状态。 |
| [外部调用](http://127.0.0.1:18127/?case=share) | 核对接收方和字段。模拟同意后故意不返回回执，界面引导人工核对。 |
| [手机宽度](http://127.0.0.1:18127/?phone=390) | 顶部切换 320、390、430 CSS 像素，或直接在小窗打开页面。此功能不模拟原生系统、真实软键盘或系统安全区。 |

参数可以组合。默认 `view=flow`、`case=kyoto`，打开即到可审阅的节点。`motion=off` 关闭动画和过渡，系统减少动效优先。`play=1` 从头播放。右上角“演示选项”可调速度、深浅色、模拟读取失败或确认过期。暂停后可逐步播放。新对话支持“京都”“订阅”“同步日历”等关键词，其他输入会给出范围提示。每次只播放一个脚本，切换示例会替换当前回放。

## 代码边界

- [scenarios.ts](scenarios.ts) 只放虚构文档、账目和工具样例。金额使用字符串，比例为人工核对的展示值。没有私有配置、用户数据、模型推理或真实调用。
- [replay.ts](replay.ts) 用现有 [applyAssistantEvent 和 turnPresentation](../src/assistant.ts) 合并样例事件、分离审批与结果未知。故意让两个独立读取逆序返回来检验列表稳定性。产品按收到的事件更新，同一工具保持原位置。样例不代表服务端的并发策略。
- [useReplay.ts](useReplay.ts) 只控制本地时钟、暂停和单步。演示秒数是脚本时间。模拟审批 10 分钟过期，切至后台暂停回放，回来后复核过期时间。真实审批期限和执行状态由服务端决定。
- [AssistantMotionPicker.vue](../src/components/AssistantMotionPicker.vue) 复用实际执行列表和只读示例，独立预览任一阶段，不改原对话的事件序列。暂停、倍速和单步仅用于设计评审。
- [build.mjs](build.mjs) 输出忽略的 `dist/`。不需要启动主服务、数据库或向量服务。请勿把预览构建产物加入正式发布包。

## 素材来源

品牌标志沿用 [应用图标](../public/icon.svg)，界面图标来自项目已有的 Lucide Vue。行程封面 [kyoto.jpg](kyoto.jpg) 用内置 ImageGen 单独生成并转为 JPEG，标题、日期和按钮为界面文字。原始提示如下。

```text
Use case: stylized-concept. Asset type: original illustrated wide editorial travel notebook panorama, edge-to-edge, 3:1 wide horizontal composition 2304 x 768 px. Kyoto in early January on a snow-dusted morning, a beautiful vintage Japanese woodblock print reinterpreted as fine contemporary magazine illustration. On the RIGHT third at 76 percent of width a beautiful prominent five-storey Yasaka-style pagoda, dark ink roofs and muted vermilion wooden beams, nearby Kyoto tiled townhouses, winter pines in deep blue-green, subtle snowy rooftop highlights, a few fine vivid red maple leaves at the far right. Behind it a small full soft coral vermilion sunrise disk at 62 percent width in a pale ivory sky. Distant layered hazy mountains in dusty jade, muted blue-green and misty duck egg shades descending in scale toward the left. The LEFT 40 percent has large open quiet PALE cream handmade paper sky, only the very faint lightest faraway mountains in mist along bottom left, no strong contrast there; leave this part free for typography added separately. Thoughtful linework and restrained grain, clean fine contours, fine pigment texture, harmonious asymmetrical composition with whitespace, sharp deliberate silhouettes, beautiful as a very shallow horizontal illustrated chapter header. Keep the pagoda and sunrise within middle 65% vertically so they survive a banner crop. No typography, letters, seals, logos, watermarks, people, frames, white borders, objects in front of the illustration, no mockup, no UI.
```
