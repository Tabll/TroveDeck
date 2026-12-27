# 网页组件与视觉约定

全站组件体系适用于登录、总览、日历、待办、知识库、账本、凭据、设置、搜索及其全部表单。

正式网页和[交互样本](../product/UI_EXPLORATION.md)共用 `AssistantMark`、`AssistantTrace` 和 `AssistantMotionPicker`。生产代码只从 `web/src` 引入这些组件。离线评审入口 `web/lab` 另行构建，案例脚本和插画只出现在样本里。

## 界面语言

- `web/src/i18n.ts` 的 `tr` 用简体中文源文案作为键。页面专用英文放在 `web/src/locales/en.json`，iOS、Android 与嵌入编辑器用 `shared/interface.en.json`，网页也读取这份共享词表。仅在显示受控的服务端提示、内置工具标签和风险说明时用 `serviceText` 或 `toolLabel` 和 `shared/service.en.json`。未知文案保留原文。任何一端都不要对用户内容或已渲染的节点批量替换文字。
- 使用完整短句和 `{0}`、`{1}` 等位置参数，以便英文调整词序。只对模板插值一次，参数中出现的占位符和特殊字符保留原样。需要单数时用数值作为首个参数并提供同键的 `#one` 译文。枚举保留稳定值，显示时在响应式上下文中取词。路由、表单值、排序与请求键均独立于语言。
- `web/src/webLanguage.ts` 用 `trove.interface.language` 存储 `zh-CN` 或 `en`。语言变化同步文档的 `lang`。异步加载按最后选择生效，加载失败不覆盖已有选择。弹窗关闭动作使用 `data-dialog-close`，避免依赖按钮译文。
- 修改词表后运行 `npm test --prefix web`。其中 `web/tests/i18n.test.mjs` 从仓库内扫描三端文案并检查占位符。同步验证登录、审批、编辑器、窄屏换行和原生资源打包。操作入口见[使用指南](../product/USER_GUIDE.md#切换界面语言)。

## 主题与交互

色彩集中在 `web/src/tokens.css`，全局规则在 `style.css`，工作台、侧栏和总览在 `workspace.css`。默认采用白色工作区、浅灰导航和松绿强调色。`theme.ts` 根据账户六位 HEX 和明暗模式生成语义变量，`AppearanceSettings` 提供浅色/深色/跟随系统、预设与网页调色、实时预览、保存/还原。`/auth/me` 返回 `theme_color` / `theme_mode` / `theme_version`，`appearance_update` 仅本人网页写入，颜色和模式共用独立版本、CSRF、幂等与审计；schema 0018 增加颜色/版本，0019 增加模式，默认 `#2d624c` / `light` / 1。旧客户端省略模式时保留已保存模式；显式非法值（含 null）拒绝，颜色与模式原子更新。

预览以用户 ID 隔离，离页清理，退出回到默认。迟到的身份读取不得覆盖同账户较新的颜色或模式。`matchMedia('(prefers-color-scheme: dark)')` 的变化事件实时更新跟随系统模式，显式浅色/深色忽略系统变化；系统信号不写账户、不使用跨账户浏览器存储。各设备登录后读取同一偏好，system 按该设备独立解析。切回浅色必须移除全部深色专用变量；默认浅色移除覆盖，精确保留既有 CSS。

浅色强调色必要时加深，深色强调色必要时提亮并使用深色按钮文字，均核对正文、选中背景和操作状态对比度。深色另外适配语义提示、头像、图表和热力图，保留其含义，不随用户颜色改变类别。文章原有颜色和图片不修改：带显式文字/底色的富文本在深色页面中保留浅色纸张表面，其余正文与助手 Markdown 使用主题。账号主题色与外观模式也供 [iOS](../architecture/IOS.md) 和 [Android](../architecture/ANDROID.md) 读取。各端按自身的背景与系统模式调整对比度，助手布局、图标动效和减少动态效果只在当前客户端生效。

| 变量 | 用途 |
| --- | --- |
| `--canvas`、`--surface`、`--surface-soft` | 页面、卡片和辅助表面 |
| `--text`、`--text-secondary`、`--muted` | 主要、次要和说明文字 |
| `--control-border`、`--control-hover`、`--control-focus` | 默认、悬停、聚焦/选中边框 |
| `--accent`、`--accent-hover`、`--accent-pressed` | 主按钮与强调状态 |
| `--positive-*`、`--warning-*`、`--danger-*` | 语义状态，不用颜色替代文字 |
| `--radius-*`、`--control-height`、`--border-width` | 圆角、高度和固定边框 |
| `--shadow-panel`、`--shadow-popover`、`--shadow-modal` | 容器层级，禁止当成输入焦点光圈 |

所有交互状态保持 **1px 边框**。浅色下悬停边框加深，聚焦或打开时继续加深；深色下逐级提高边框对比度。禁止增加 outline、外扩 box-shadow 或改变边框宽度。焦点规则必须优先于 hover，包括鼠标停在已聚焦控件上。普通控件实测颜色为 `#c9d4cd` → `#7b9283` → `#285e48`，outline 为 0px、焦点阴影为 none。危险/主要操作采用各自语义色，同样保持尺寸。动态效果遵从 `prefers-reduced-motion`。

## 组件入口

基础组件在 `web/src/components/ui/`。通用表单组件于 `main.ts` 全局注册，类型在 `global.d.ts` 声明；`UiPopover` 由选择器等内部导入复用。不引入额外 UI 框架或常驻服务。

| 组件 | 职责和约定 |
| --- | --- |
| `UiField` | 标签与控件 ID 关联；`#label` 插槽允许动态说明；原生文件输入可用 `html-for` 指定 ID |
| `UiColorPicker` | 六位 HEX 输入和网页样式 H/S/L 调色条，保留 range 键盘语义；无系统颜色对话框，非法色值禁存 |
| `UiInput` | 文本、密码、数字、金额及 `as="textarea"`；保留原生 autocomplete、required、maxlength 等语义 |
| `UiButton` | 共用按钮结构；表单取消/弹层操作显式 `type="button"`，提交按钮保留原有 submit 语义 |
| `UiCheckbox` | 可点按的标签、原生复选语义、自定义外观、布尔 v-model 和 change 事件；indeterminate 半选状态同步 DOM 属性与 aria-checked=mixed |
| `UiSelect` | 字符串/数字/null 值与 options；支持 required、disabled、editable 分类输入、键盘导航和类型前缀定位 |
| `UiDatePicker` | 日期或 `with-time` 日期时间；日历、月/年网格、时分秒选择、手动输入、清空和有效性校验 |
| `UiPopover` | 弹层位置、窗口/可视视口避让、尺寸变化重定位、外部点击、嵌套菜单和 Escape |
| `UiDialog` | form/section 对话框与错误反馈；错误在弹窗内显示。`dialogs.ts` 管理 inert、Tab 循环、背景滚动和焦点恢复 |
| `UiLoadState` | 首次读取、失败重试、刷新旧结果的统一反馈；只有真实读取成功后才渲染业务空状态 |

示例：

```vue
<UiField>
  <template #label>优先级</template>
  <UiSelect v-model="priority" :options="priorities.map((label, value) => ({ value, label }))" />
</UiField>
<UiField>
  <template #label>业务日期</template>
  <UiDatePicker v-model="businessDate" :today="today()" required />
</UiField>
```

不再新增 `<select>`、`<datalist>`、`input[type=date/time/datetime-local]`。文件选择仍使用浏览器文件选择能力，页面中的入口和字段经过统一样式处理。金额继续是字符串，不因 UI 组件改为浮点金额。

## 键盘、焦点与弹层

选择器提供 combobox/listbox/option 语义，方向键移动、Home/End 跳转、Enter/Space 确认、Escape 关闭、Tab 退出。必填选择器使用不可见的原生校验代理；验证失败定位到可见控件并显示错误，代理不参与 Tab 顺序。

日历的日期按钮具有完整日期名称，方向键逐日/逐周移动，Home/End 移到周边界，PageUp/PageDown 切换月份，Enter 选择。日期面板内部 Tab 循环，Escape 回到触发器。秒选择器的 Escape 只关闭该菜单，第二次才关闭日历；不会顺带关闭外层编辑表单。

弹层挂到当前对话框内部，无对话框时挂到 body。不能总是挂 body，否则会绕开或被对话框的 inert / 焦点范围阻挡。嵌套菜单通过组件上下文识别父弹层。打开后先计算位置、等待可见样式提交，再移动焦点。监听 resize、scroll、visualViewport 与内容尺寸；真实手机键盘行为仍需真机补验。

手机使用底部导航、紧凑统计、成组筛选、单列表单和可滚动的全屏对话框。金额、标题、时间不挤进缩小的桌面表格。提交区域独立保留，正文单独滚动；导入从映射切到核对时回到正文顶部。

标题与段落共用 `overflow-wrap: anywhere`，长英文标识符和链接必须在容器内换行。检查不能只比较页面宽度；可滚动详情面板内部也需比较 scrollWidth / clientWidth，防止页面本身不溢出但内容被裁切。

## 数据读取与失败

首页、四模块和设置页使用 `readState.ts` 与 `UiLoadState`。初始数据未到达时不得显示虚假的零余额、空列表、保险库不可用或 NAS 状态。失败在对应区域明确提示并提供“重新读取”；只有成功响应才能进入业务空状态。

刷新时保留上次成功结果，人工刷新显示更新提示，失败标注“尚未确认最新状态”。定时轻量刷新不反复隐藏内容或清空表单焦点。每次读取先捕获筛选参数，全部依赖完成后一次性更新；只有最后一代请求可以写回，离开页面后的迟到结果也忽略。写入仍依赖原业务接口、幂等键和 expected_version，读取组件不替代这些约束。

`tools/qa/read_fault_proxy.py` 仅为本机合成环境提供 hold / fail / pass 三种读取场景，固定连接 18042，监听 127.0.0.1:18043，拒绝所有写方法。它不是生产服务，不可对接生产密钥；验收后停止。

## 日期与时间

- `api.dateText()` 委托 `datetime.formatTimestamp()`；所有时间戳显示 **YYYY-MM-DD HH:mm:ss**，依照用户时区，24 小时制。包含页头、待办截止时刻、处理记录、资料/凭据更新时间、客户端有效期、审计和备份时间。
- 日期型字段（业务日期、期初日期、仅日期的截止项）显示 **YYYY-MM-DD**，不虚构 00:00:00，不转换时区。默认“今天”由账户时区取得，日期控件传入 `today()`。
- 日历纯逻辑在 `calendar.ts`：真实日期、闰年、跨月、跨年和时分秒范围均校验。手动输入不能把 2 月 30 日自动滚到 3 月。
- 具体截止时刻编辑仍明确采用设备时区。`deviceDateTime(value, true)` 保留秒；提交经 `deviceDateTimeToISO` 转回带时区时间。保留已有夏令时重复时刻，拒绝不存在的当地时刻；仅编辑其他字段时保留原时间精度。
- 用户时区决定显示，事项时区决定到期语义；更换显示格式不改变后端存储或 SQL 统计。
- 日程编辑的墙上时间采用计划中显式选择的 IANA 时区，由服务端解析；不能复用待办“设备时区”的转换规则。

## 后续改动检查

修改共享组件后，至少覆盖一个外层表单中的嵌套菜单、键盘关闭与恢复焦点、一个 required 空值、一个禁用控件，以及窄屏视口。涉及日期转换时运行 `npm run test --prefix web`，所有前端改动运行 `npm run build --prefix web`。静态预览需要重新加载页面；构建成功不等于浏览器体验已经验收。

## 图文编辑与阅读

`ArticleComposer.vue` 处理标题、资料库、草稿、保存与冲突；`RichArticleEditor.vue` 负责富文本和图片导入，后者可独立复用。编辑器随第一次打开文章表单按需加载，不增加账本/待办等页面的初始编辑器负担。工具栏继续使用 UiButton/UiSelect，自定义字体/颜色菜单，编辑区边框仅变色且始终1px。

`richArticle.ts` 清理不可信剪贴板与预览片段，保留常见文字排版；外部图片先替换为不联网的占位节点，归档成功才替换为内嵌图片。失败节点关联重试/补传/移除控件，保存依赖全部图片处理完成。编辑和阅读共享 `.rich-content` 排版；正文、表格和图片保持容器宽度内可读。长文编辑区独立滚动，外层弹窗也可滚动，不能用 overflow:hidden 截断不可达内容。文章自带文字颜色是内容格式，工具栏与边框仍使用应用主题变量。

## 日历与工资（2026-10-13）

`calendar.css` 基于既有 tokens，新增雾蓝/豆沙语义色。`ScheduleEditor`、`ScheduleDetail`、`PlanCard` 在日历与账本复用；`PayrollPanel` 展示余额、期间缴纳和工资。`SalaryFields` 在计划/工资编辑复用，`SalarySummary` 显示服务端公式和分配；`SalaryDialog` 在账本/日历共用，`AccountDialog` 在普通账户、缴纳账户和嵌套新建中共用。所有选择器、日期时间和表单继续使用 Ui*，固定1px边框。

月视图提供周一开始的42天网格；周视图以当天清单承载完整详情，日程视图按日分组。手机月格只显示日期和来源圆点，完整事项放在选中日期下方，避免缩小桌面文字。方向键/首尾键/翻页键可导航日期。虚线表示预计执行，已发生金额不与预计混合。

Vue响应式API对象不能直接 structuredClone；编辑器使用JSON配置独立副本，避免弹窗打开异常或尚未保存就修改列表。计划预览由服务端Decimal计算，前端不自行重算缴纳金额。`payroll.css` 仅使用语义变量；手机表单逐列展开，保持桌面全部功能。账户弹窗 Teleport 到 body，避免在工资表单中嵌套 form 导致外层误提交；焦点返回原入口。

工资月份用网页年/月选择器，发薪日期用日期组件。实时预览防抖并清除过期结果；失败显示重试，不能用旧金额启用保存。复杂预览用 POST JSON，配置和长备注不进入 URL。待确认工资和待处理待办分别显示对应状态。


## 个人资料组件

`SettingsPage` 从路由片段推导唯一当前分类。桌面链接和手机 `UiSelect` 共用分类定义。桌面链接保留正常的链接行为，使用 `aria-current` 标记当前项。宽度不超过 767 px 时改用吸顶选择器和更多账户操作，窄屏与宽屏互换时沿用当前分类。选择器的菜单通过 `listClass` 单独控制高度，短屏可滚动。

只挂载当前内容。时区草稿由设置页持有，`KeepAlive` 只保留个人资料和外观，外观失活时清除全局预览。设置页按账户隔离。涉及密码、令牌和邮箱的表单随所属分类卸载。最近操作和客户端单独读取和重试，读取失败只在对应面板显示。

`InterfaceSettings` 在通用设置中集中语言和助手动效。语言沿用浏览器级选择，动效与减少动态效果由 `App.vue` 传入并按账户在本机保存。助手只读取当前样式。预览在表单外使用 `UiDialog`，通过本地示例展示状态。

`settings.css` 由设置页按需加载。内容区网格给相邻卡片留 20 px，宽度不超过 767 px 时留 16 px。个人资料与外观按卡片实际宽度调整预览布局。各面板共用内边距和标题图标位置，卡片内的消息沿正文对齐。独立表单、加载反馈和弹窗保留各自的交互边界。

`ProfileSettings` 在个人资料分类独立加载与保存，个人客户端区域读取失败不会阻塞资料编辑。`UserAvatar` 用于名片预览、侧栏和顶部，`profile.ts` 集中维护内置图标、配色与显示名称回退。`profile.css` 使用语义色变量；新增紫/灰配色也定义在 tokens 中，便于后续主题覆盖。

`UiChoiceGrid` 为可复用单选图标/配色网格，提供 radiogroup/radio、aria-checked、单一 Tab 停靠点、方向键及 Home/End，所有状态仍是固定 1px 边框。头像只由白名单 Lucide 图标组成，页面没有上传入口。未保存的预览不修改全局身份，保存成功才同步；冲突显示明确的重新载入操作并保留草稿，网络结果未知可使用相同幂等键重试。


## 账本统计图表

`AnalyticsPanel` 在统计页签按需加载，复用 `ChartCard`、`CartesianChart`、`DonutChart`、`RankBars`、`SpendingCalendar`、`WaterfallChart`。SVG/CSS 图表无额外依赖，配色集中为 tokens 的 `--chart-*` / `--heat-*`；坐标与比例允许浮点计算，金额标签保持服务端十进制字符串，不能据图形值重新记账。

图例可切换系列，坐标轴随可见系列调整；柱图保留零轴和负值，资产折线明确标注自适应纵轴。热力按正向消费日分位分级，避免房租等单个大值让所有日常支出同色。每张主要图都有可展开数据表，日期/账户可定位明细，图表支持焦点及方向键，不依赖仅悬停可见的提示。无数据不绘制模拟走势或虚构比较。

统计筛选与明细筛选分开存入 URL，切换账本/刷新/跳转后保持；页面的查询结果标题取响应的范围和币种，避免未提交表单与旧结果混搭。所有选择器继续使用 UiSelect/UiDatePicker，交互边框固定 1px。窄屏逐张排列，指标改为紧凑行，坐标标签随真实容器宽度减少；少量类别的轴标签全部保留。

## 资料生命周期操作

知识库列表和阅读区共用 `DocumentMenu`（原 `DocumentActions` 作为旧组件保留），移入和永久删除共用 `DocumentDeleteDialog`。资料/回收站视图使用明确的选中状态；手机列表保留选择、检索状态和操作菜单，详细操作在阅读页/弹层中完成。确认窗口显示目标名称、恢复边界和影响，默认聚焦取消，提交期间关闭与重复提交均禁用；复用主题颜色和固定 1px 边框，不使用系统确认框。

`DocumentSelectionBar` 提供全选本页、半选、计数、清空和对应批量动作，复用 UiCheckbox/UiButton；手机按钮自动换行。`documentSelection.ts` 保存选择时的标题、库、版本和摘要快照；刷新只移除失效选择，不能推进版本或加入新资料。分页/筛选/视图切换清空选择，清理中资料禁选。单项与批量共用同一确认框，标题列表独立滚动，错误在弹窗内显示；危险操作显示准确数量。

## 工作台与助手输入

`App.vue` 管理工作台导航、全局搜索与用户偏好。宽屏固定侧栏，窄屏弹出导航，专注模式随时可唤回导航。小于 768 px 的业务页保留底部入口。助手输入工具按对话列的实际宽度收放。资料范围对话框离开输入表单渲染，避免“取消”触发表单发送。全局搜索在弹窗、输入法组合及富文本编辑时让出快捷键。

`assistantAppearance.ts` 对用户分区的本机偏好做白名单过滤，读写失败时继续使用内存。主题色和明暗模式沿用服务端版本检查。默认布局对话的正文上限为 752 px，专注为 676 px。分栏成果面板在 1100 px 及以下转为对话框，切换时维护焦点和背景不可交互状态。降动效同时尊重系统和网页选择，保留状态文字和图标。

`assistantActivity.ts` 从已有事件与历史还原摘要，依稳定键替换工具，保留返回顺序不同的并行步骤。仅在有服务端时间戳时展示耗时，审批拒绝、过期不计入执行次数。等待授权、断线、结果未知均停用忙碌指示。用户上翻、展开工具详情时保留阅读位置，重载以前的消息时按插入高度补偿。历史分页、审批与成果详情各自处理过时响应。

`AssistantComposer` 封装自适应文字区、图片草稿、上传/粘贴/拖入、底部范围与模型按钮、思考强度和发送/停止。`UiPopover` 增加 `side="top"`、`align="end"`，复用现有避让、焦点与Escape；不增加原生select或系统弹窗。边框一直1px，只改变颜色，composer静态轻阴影不随焦点扩大。`--assistant-user-surface`、`--shadow-composer` 由tokens统一提供。

`AssistantEffortSlider` 管理独立的连续视觉进度与管理员配置的离散档位；拖动使用 Pointer Events/capture，松开平滑吸附，离开轨道仍可拖动，取消、失焦、模型选项改变和卸载均释放拖动状态。44px 命中区、slider 语义、方向键/Home/End 和单档禁用状态保留可访问性。滑轨/滑钮边框固定1px，聚焦优先于悬停。三层不同速度、大小和透明度的粒子固定铺满整个轨道，只裁剪显示区域；每层用两个相同片段向左无缝循环，不能随档位重建 DOM 或缩放粒子层。末段连续混入主题色至紫色的渐变；浅深色使用现有主题变量，`prefers-reduced-motion` 停止动画与过渡。

`AssistantTurn` 负责右侧用户气泡、图片预览、执行过程/思考/工具折叠、直接可见的审批与结果未知卡片；正文复用 `AssistantMarkdown`。回复用量呈现以本地迭代约定为准，`AssistantUsage` 保留在管理员用量记录中展示明细。最终答复与过程在同一轮内分开，不能把待审批调用藏到折叠区。所有时间戳仍使用统一dateText；用时是持续时间而非日期。

底栏七项导航的断点与全局手机断点767px一致，避免600–767px出现第二行覆盖输入框。320px菜单宽度自动限制在视口内，代码与表格独立滚动。

## 助手全屏版式（2026-10-21 本地迭代）

助手路由使用 `App.vue` 的 `.assistant-shell`，隐藏重复的全局顶栏；`.page-content` 去掉最大宽度和外边距。页面只保留紧凑的对话操作入口，原大标题与说明不再占用可见空间，语义标题保留给屏幕阅读器。手机端保留全局搜索和设置入口。

整个助手视图使用 `100dvh` 和连续的 flex/min-height:0 布局；`.assistant-feed-region` 是可伸缩区域，只有 `.assistant-feed` 滚动，`.assistant-compose-area` 自然停靠底部。不要给发送区额外叠加与侧栏无关的 viewport fixed 定位。回到最新消息按钮在消息区定位，图片或多行输入改变输入区高度后仍留在输入框上方。

手机端为固定高度 64px 加安全区的导航预留空间；高度不超过600px时缩小缩略图和输入框、隐藏辅助脚注，让短视口保留发送操作。新对话采用简短问候与三个紧凑建议入口。样式只作用于助手路由，其他模块沿用原页头与留白。此段描述当前本地源代码，正式部署状态见 CONTEXT。

回复移除逐轮用量面板，复制按钮后展示本次问答所有模型调用的规范化 `total_tokens` 之和；不重复添加缓存或思考子项。悬停回复或键盘焦点在回复内时显示，触控设备直接显示。预留文字宽度避免悬停跳动，窄屏将复制与总数作为一组换行；未提供和不完整报告保留明确状态，后端明细记录与管理员用量页不变。

`AssistantHistory` 独立管理历史读取、行内归档/恢复图标、多选和批量操作，不再依赖打开当前对话后操作。每行的复选框、打开对话按钮和操作按钮为平级元素，避免嵌套按钮。`conversationSelection` 保存标题、版本和归档状态快照；更新、失效或活动中的条目移出选择，过滤时清空，最多100条，只全选已加载范围。已归档列表增加单条/批量删除，复用 `AssistantConversationDeleteDialog` 显示标题、数量、保留范围与不可恢复说明，默认聚焦取消，提交期间关闭及重复提交禁用。所有边框保持1px；窄屏复选及图标保留44px触控高度。


## 文档工作区（2026-10-23）

`App.vue` 的 document-shell 隐藏重复全局顶栏；右侧采用紧凑工具栏、空间导航与独立滚动的 document-canvas。手机使用可关闭导航抽屉，打开时阅读区 inert，底部为既有七项导航预留安全区。全部颜色来自 tokens，边框保持 1px，通过悬停/焦点颜色区分状态。

`DocumentTree`/`DocumentTreeBranch` 分页加载层级，`DocumentReader` 负责面包屑、正文、目录和关联；`DocumentMenu`、设置、上传与历史弹窗复用 UiPopover/UiDialog/UiSelect。`ArticleComposer` 同时支持原模态用法与工作区内联编辑，草稿按空间、模板和上级页面隔离。`DocumentSelectionBar` 的 actions 插槽承载批量检索开关，继续使用版本快照与删除确认组件。Markdown 与 HTML 清洗复用现有安全渲染器，不引入新的 UI 框架。

## 系统设置的后台分区

`AdminPage` 是管理员入口，使用 `adminNavigation.ts` 的稳定 hash 切换用户与套餐、智能助手、检索模型、存储与备份。会员管理提取为 `MembershipAdmin`，其他分区复用既有配置组件；只挂载当前分区，离开时清理轮询和未保存的密钥字段。分区链接支持键盘焦点、浏览器返回和刷新；导航使用固定 1px 边框及现有主题变量，窄屏为两列。

`SettingsPage` 仅承载个人资料、外观、安全、时区、本人 MCP 客户端与审计，不再请求系统存储状态。后台 `StorageStatus` 独立读取/重试，不把 `/system/status` 的本人资料库数量误称为全站统计。管理员快捷链接只负责导航，手机端也能找到后台。

路由守卫将旧 `/settings#assistant-config`、`#embedding-settings`、`#storage-config` 重定向至 `/admin` 的同名分区，保留查询参数；个人 `#appearance`、`#profile` 不变。普通用户不能挂载管理组件，服务端管理员校验仍是最终权限边界。

## 公开品牌页面

未登录首页的深色品牌令牌限定在 `.public-home` 内；账户外观继续通过既有 `theme.ts` 管理，二者不共享持久偏好。沿用 UiButton/UiField/UiInput/UiDialog，固定 1px 边框，不新增 focus ring。UiDialog 的 `showError` 默认为 true；登录弹层由 AuthForm 在表单内显示一次错误。

粒子页面拆成 `PublicHomePage.vue`（入口）、`ParticleVault.vue`（可访问控制和懒加载生命周期）、`publicHome/particleScene.ts`（GPU 场景）和 `motion.ts`（循环及阻尼）。场景不请求 CDN、不使用用户内容或模型。组件离开销毁 RAF、观察器、事件、几何体、材质、上下文；后台/离屏不推进动画，恢复不追赶时间。减少动态效果直接展示静态展开结构，保留旋转。自动动画必须提供可键盘触达的暂停控制。

助手来源与成果复用 `UiDialog/UiPopover/UiCheckbox/UiSelect`：资料范围位于输入框内，引用编号支持聚焦/悬停与点击，成果在可收起侧栏审阅；小于1100px覆盖对话工作区并使其 inert，关闭保留输入。`AssistantChangePreview` 用加减符号和语义色显示差异，不能只靠颜色传达删除/新增。沿用账户主题变量与固定1px边框。
