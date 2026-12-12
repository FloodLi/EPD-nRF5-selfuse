# html/ — Web Bluetooth 上位机（纯静态）

本目录是设备的浏览器端上位机：连蓝牙、刷固件时间、传图、涂鸦、裁剪、抖动、发 RLE 数据。
**没有构建步骤**，没有 npm、没有模块打包 —— 改完直接刷新页面就是新版本。

部署：`.github/workflows/static.yml` 在 `main` 分支 `html/**` 变更时把整个 `html/` 目录
发布到 GitHub Pages（`https://tsl0922.github.io/EPD-nRF5`）。本地可直接双击 `index.html`，
或起任意静态服务器。

固件侧协议见 `EPD/AGENT.md` §6；全局约定见仓库根 `agent.md`。

---

## 1. 文件与加载顺序

```html
<script src="js/dithering.js"></script>  <!-- 调色板 + 抖动算法 + 像素打包 -->
<script src="js/rle.js"></script>        <!-- RLE 压缩（与固件解压严格配对） -->
<script src="js/paint.js"></script>      <!-- PaintManager 类：画笔/橡皮/文字/撤销 -->
<script src="js/crop.js"></script>       <!-- CropManager 类：裁剪模式 -->
<script src="js/main.js"></script>       <!-- 全局状态 + BLE + UI 绑定 -->
```

`index.html` 末尾还有一段百度统计脚本。

> **顺序不能动**。全部是普通 `<script>`（非 module），靠全局符号互相引用：
> `main.js` 的 `onload` 里 `new PaintManager(...)`、`new CropManager(...)`；
> `dithering.js` 定义的 `rgbPalette`/`processImageData` 直接暴露在全局。
> 改成 ES module 会连锁破坏所有跨文件引用。

| 文件 | 关键导出 |
|---|---|
| `js/main.js` | `EpdCmd`、`canvasSizes[]`、`write()`、`writeImage()`、`sendimg()`、`connect()`、`handleNotify()`、`updateDitcherOptions()` |
| `js/dithering.js` | `rgbPalette`/`fourColorPalette`/`threeColorPalette`、`adjustContrast`、`*Dither`、`ditherImage`、`processImageData`、`decodeProcessedData` |
| `js/rle.js` | `rleCompress`、`rleCompressMTU` |
| `js/paint.js` | `class PaintManager` |
| `js/crop.js` | `class CropManager` |
| `css/main.css` | 全部样式；`.debug` 类元素仅在 `?debug=true` 下显示 |
| `v1.5/` | 旧版上位机静态副本，仅供老固件兜底，不参与开发 |

---

## 2. BLE 握手流程（`preConnect` → `connect`）

```
navigator.bluetooth.requestDevice({filters:[{services:['62750001-…']}]})
  → bleDevice.gatt.connect()
  → getPrimaryService('62750001-d828-918d-fb46-b6c11c675aec')
  → getCharacteristic('62750002-…')   ← 命令/通知特征，保存为 epdChar
  → getCharacteristic('62750003-…').readValue()   ← 固件版本，缺失则提示升级 + 引导去 v1.5
  → epdChar.startNotifications()
  → write(EpdCmd.INIT)                ← 触发行握手
```

三条 UUID 尾号分别是 `0001`（服务）/ `0002`（命令）/ `0003`（版本），基址相同。
**这三串同时硬编码在固件的 `BLE_UUID_EPD_SVC_BASE` 里，是跨端契约。**

### 握手回来的是什么

固件在通知打开时会先发**一包二进制配置**（13 字节 `epd_config_t`），之后才是文本消息。
`handleNotify(value, idx)` 用 `idx == 0` 区分：

| idx | 内容 | 解析方式（`main.js`） |
|---|---|---|
| `0` | `epd_config_t` 原始字节 | `[0..6]` → 引脚（7 字节 hex）；`[10]` → 若有则追加为 en 脚；`[7]` → 驱动型号下拉框 |
| `≠0` | UTF-8 文本 | `mtu=<n> rle=1` → 更新 MTU 输入框并 `rleSupport = true`；`t=<ts>` → 仅 debug 下打印远端时间 |

> `idx` 由 `msgIndex++` 生成，`resetVariables()` 时归零。**如果固件改了「第一包必须是配置」的
> 行为，这里的解析会全部错位**（把文本当配置去解析，引脚框会变成乱码）。

---

## 3. 命令封装

`write(cmd, data, withResponse = true)` 是全链路唯一出口：

- 把 `cmd` + `data` 拼成 `Uint8Array`，经 `enqueue()` 串行化（`chain = chain.then(...)`），
  避免 BLE 写并发导致的 `GATT operation already in progress`。
- `data` 支持 hex 字符串（`hex2bytes`）或 `Uint8Array`。
- `withResponse=false` 走 `writeValueWithoutResponse`（吞吐关键，见下）。
- `debugMode` 时把整包 hex 打到日志（`⇑` 上行 / `⇓` 下行）。

`EpdCmd` 与固件 `enum EPD_CMDS` 一一对应：

```js
SET_PINS 0x00  INIT 0x01  CLEAR 0x02  SEND_CMD 0x03  SEND_DATA 0x04
REFRESH  0x05  SLEEP 0x06  SET_TIME 0x20  WRITE_IMG 0x30
SET_CONFIG 0x90  SYS_RESET 0x91  SYS_SLEEP 0x92  CFG_ERASE 0x99
```

改 opcode 必须两边同时改，且**不能复用已废弃的值**（老网页会打进来）。

---

## 4. 传图：分块、RLE、flags

`sendimg()` → `writeImage(data, step)`。

```
chunkSize = 输入框 mtusize − 2        // mtusize 来自固件 notify（247−3=244），减 2 留给 cmd+flags
rleChunks = rleSupport ? rleCompressMTU(data, chunkSize) : null
useRle    = rleSupport && rle 总长 < 原始长度     // 只在真的更短时才用
```

每块的 payload 首字节是 **flags**（不是固定值）：

```js
// 支持 RLE 的新固件（当前路径）
flags = (step === 'bw' ? 0x00 : 0x01)   // bit0: 0=黑白面 1=彩色面
      | (i === 0 ? 0x02 : 0x00)         // bit1: 首块
      | (useRle ? 0x04 : 0x00);         // bit2: 本块是 RLE 流
// 无 RLE 支持的老固件
flags = (step === 'bw' ? 0x0F : 0x00) | (i === 0 ? 0x00 : 0xF0);
```

**两套编码共存是刻意的**，老固件按自己的位定义解析。新增位之前先确认固件端
（`EPD_service.c` 的 `EPD_CMD_WRITE_IMAGE` case）也认识。

### 流控：确认间隔

`interleavedcount`（默认 50）：连续发 50 包 `withoutResponse` 才发 1 包 `withResponse` 做一次
流控对齐。调大 → 更快但可能丢包（表现为图像错位/整屏歪）；调小 → 稳但慢。
UART/BLE 缓冲只有几 KB，**不要设成 0**。

### 每块的完整性

`rleCompressMTU()` 会在**编码单元边界**切块，绝不把一条 RLE 码劈成两半：
`codeLen = (control & 0x80) ? 2 : control + 2`。同时把字面量段上限压到 `min(chunkSize-1, 128)`，
保证单条码不超 MTU。固件端 `rle_decompress_from()` 若发现剩余字节不够一个完整码会 `break`
等下一包 —— 所以**切块规则是硬契约**，只改一侧 = 静默丢像素。

---

## 5. 像素格式（三端必须一致）

`processImageData(imageData, mode)` 的产物直接就是发上屏的字节流：

| 模式 | 位深 | 布局 | 固件消费方 |
|---|---|---|---|
| `blackWhiteColor` | 1bpp | **每行按字节对齐**（`byteWidth = ceil(w/8)`），MSB 在左 | UC8176/SSD16xx 等 |
| `threeColor` | 1bpp ×2 | 半段黑面 + 半段红面，各自行对齐 | BWR 驱动（分两次 `writeImage`） |
| `fourColor` | 2bpp | **连续打包（不按行对齐）**，`shift = 6 - (x%4)*2` | JD79668/JD79665 |
| `sixColor` | 4bpp | 连续打包，高/低半字节 | 目前**无固件型号支持** |

> `fourColor` 连续打包隐含要求 **屏宽 % 4 == 0**（400/648/800 都满足）。换成 398 之类的宽度会
> 逐行错位。`sixColor` 在 UI 里可选，但固件没有六色型号，发过去只会画错 —— 属于预留。

### UC8159 特例

UC8159 系列（型号 `08/09/0e/0f`）不吃「黑面 + 红面」，要**每像素 4bit 交错**：

```js
if (['08','09','0e','0f'].includes(driver)) writeImage(convertUC8159(bw, red), 'bw');
```

`convertUC8159()` 与固件 `UC8159_SendPixel()` 是同一个算法的两份实现（`0x04`红 / `0x00`黑 /
`0x03`白，每字节两像素）。**改一处必须改另一处**，否则这几块屏直接花屏。

---

## 6. 抖动与画布

- 调色板：`rgbPalette`（六色，含 `value` 字段对应固件 4bpp 索引）、`fourColorPalette`、
  `threeColorPalette`。颜色匹配走 **CIELAB 距离**（`rgbToLab` / `labDistance`），比 RGB 欧氏距离
  更接近人眼；三色模式下先过阈值再判红。
- 算法：Floyd-Steinberg / Atkinson / Stucki / Jarvis / Bayer / none，`ditherImage(imageData, alg,
  strength, mode)` 统一入口；`strength`(0–5) 控制误差扩散强度，`adjustContrast(factor)` 在前端先
  调对比度（默认 1.2）。
- **往返**：`processImageData` → `decodeProcessedData` 把量化结果画回画布，让你所见即所发。
  改了打包规则没改 decode，预览就会与实屏不符。
- `PaintManager`：画笔/橡皮/文字、撤销重做（`saveToHistory`）、文字元素与线段重绘
  （`redrawTextElements` / `redrawLineSegments`）。**抖动每次都会重刷画布**，所以文字/线条必须
  能重绘，否则抖动一次就消失。
- `CropManager`：画布比例与图片不一致时进入裁剪（缩放/平移/触摸双指）。裁剪模式下禁止
  `sendimg()` / `downloadDataArray()`。
- 画布尺寸表 `canvasSizes[]` 有 26 项，**远多于固件支持的 17 个型号**，是为其它屏预留的；
  尺寸与驱动不匹配时 `sendimg()` 会弹二次确认（不阻止）。

---

## 7. 开发模式（`?debug=true`）

- 深色主题 + 显示所有 `.debug` 元素（引脚框、MTU、确认间隔、画布尺寸、任意命令发送）。
- 日志里输出上下行 hex、收到的配置、MTU 更新、远端/本地时间对比。
- 「下载数组」按钮（`downloadDataArray`）可导出即将发送的字节，用于离线核对格式。

非 debug 模式下这些控件都 `display:none`，但 DOM 仍在，`getElementById` 不会失败。

---

## 8. 已知问题 / 坑

1. `index.html` 第 211 行有一个**没有对应开标签的 `</optgroup>`**（字体下拉框里）。浏览器会容错，
   但改这段 HTML 时容易被带偏。
2. `mtusize` 输入框默认 `20`，真正的值要等固件 `INIT` 回来的 `mtu=244` 覆盖。
   **在收到 notify 之前手动发图会用 20 字节的块**（慢但不会错）。
3. 百度统计脚本会向外部发请求；离线/内网部署可整段删掉。
4. 版本特征是「有则读、无则提示」：老固件没有 `0x0003` 特征，会弹窗并引导到 `v1.5`。
   **不要为了"统一"把这段兜底删掉**，它是老设备的唯一入口。
5. `updateDitcherOptions()` 会按驱动 `<option data-color data-size>` 强制改写画布尺寸和颜色模式，
   并立刻重绘；改驱动下拉框的表项时，`data-*` 属性必须与 `canvasSizes[]` 的 `name` 完全一致。
6. `processImageData()` 里 `fourColor` 分支的注释写着「0x02(红), 0x03(黄)」，与实际调色板
   **相反**（`fourColorPalette` 是红=`0x03`、黄=`0x02`，与固件 `color4()` 一致）。
   以调色板为准，注释是旧的；顺手改注释可以，改数值会让红黄互换。

---

## 9. 修改与验证

| 想改 | 改哪里 | 注意 |
|---|---|---|
| UI/布局 | `index.html` + `css/main.css` | id 是 `main.js` 的锚点，改名要同步 |
| 新驱动选项 | `index.html` 的 `<select id="epddriver">` | `value`=型号 ID（`0e` 这种两位小写 hex），`data-color`/`data-size` 必填 |
| 新抖动算法 | `dithering.js` + `index.html` 下拉框 | 必须返回 `ImageData`，且与 `ditherImage` 签名一致 |
| 传图协议 | `main.js` 的 `writeImage` | 同步 `EPD/EPD_service.c` 与 `rle.js` |
| 调色板 | `dithering.js` 三个 palette | `value` 必须与固件 4bpp 索引一致 |

验证方式（本机可做，无需硬件）：

```bash
# 1) 语法/加载顺序自检：打开页面看 console 有无 ReferenceError
open html/index.html            # macOS
# 2) 无硬件时验证打包逻辑：浏览器 console 里跑
#    processImageData(new ImageData(4,4), 'fourColor')  → 长度应为 4
# 3) 有硬件时：chrome://bluetooth-internals 或直接连设备，?debug=true 看 hex
```

真机联调建议顺序：`连接` → 看日志出现「固件版本」→ 引脚/驱动自动回填 → `日历模式`
（验证握手与通知）→ `发送图片`（验证分块/RLE）→ 换 `5.83/7.5` 屏验证 UC8159 特例。

---

## 10. 禁则

1. 不要改三条 UUID（跨端契约，已发布的网页 + 已出厂设备）。
2. 不要改 `EpdCmd` 数值、`WRITE_IMAGE` flags 位定义、RLE 切块规则 —— 都是与固件的硬契约。
3. 不要引入构建工具/ES module/框架。这个目录的价值就是「双击即用、Pages 直接托管」。
4. 不要给 `v1.5/` 加新功能；它是老固件的兜底页面，保持冻结。
5. 不要假定 `epdChar` 一定存在：所有写操作必须先过 `write()` 的空值检查。
6. 不要用 `alert`/`confirm` 做高频路径的提示（现在只在发图前/清屏前用，保留这个克制）。
