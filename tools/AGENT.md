# tools/ — 构建辅助脚本与二进制工具

本目录是「编译完到能刷进设备」之间的桥梁：打包 DFU/整包、合并 hex、生成字体。
固件本体不在这里，构建入口是仓库根的 `Makefile.nRF52`。

协议与型号见 `EPD/AGENT.md`、排版见 `GUI/AGENT.md`、全局约定见根 `agent.md`。

---

## 1. 清单

| 路径 | 类型 | 用途 | 平台 |
|---|---|---|---|
| `ci_package.sh` | Bash | **CI/Linux 打包**：ota.zip + settings.hex + full.hex | Linux/macOS |
| `merge_hex.py` | Python3 | `mergehex` 的纯 Python 替代（无依赖） | 任意 |
| `build_fonts.py` | Python3 | 用 `bin/bdfconv.exe` 从 BDF 生成 `GUI/fonts.c` | **仅 Windows** |
| `make-ota-nrf52.bat` | Batch | 旧版 Windows 打包（等价于 ci_package.sh） | Windows |
| `make-ota-nrf51.bat` | Batch | nRF51 老工程打包 | Windows |
| `font.txt` | 数据 | 中文/符号**字形白名单** | — |
| `fonts/*.bdf` | 数据 | 文泉驿 9pt/12pt 点阵源（约 9MB） | — |
| `fonts/u8g2_font_helvB14_tn.c` `…18_tn.c` | C 源码 | 数字用西文字体（直接编进去，不生成） | — |
| `bootloader/bl_nrf52811_xxaa_s112.hex` | 二进制 | S112 版 bootloader，合并 full.hex 用 | — |
| `priv.pem` | 密钥 | DFU 签名私钥（**已入库**） | — |
| `bin/nrfutil.exe` `mergehex.exe` `bdfconv.exe` | Windows exe | 旧流程依赖（`.gitignore` 里有 `!tools/bin/*.exe` 例外） | Windows |

---

## 2. `ci_package.sh`（首选路径）

```bash
# 前提：nrfutil 6.x（Python < 3.11）+ python3，在仓库根执行
bash tools/ci_package.sh _build/nrf52811_xxaa.hex dist
```

| 环境变量 | 默认 | 说明 |
|---|---|---|
| `FW_VER` | `0x1a` | 应用版本号，**必须与 `EPD/EPD_service.h` 的 `APP_VERSION` 一致** |
| `KEY_FILE` | `tools/priv.pem` | DFU 私钥 |

产出（`BASE` = 输入 hex 的文件名去扩展名）：

| 文件 | 内容 | 用途 |
|---|---|---|
| `<base>-ota.zip` | 应用 + init packet，`--sd-req 0x126 --sd-id 0x126 --hw-version 52` | 已 bootloader 设备 OTA |
| `<base>-settings.hex` | bootloader settings 页（含 CRC、版本） | 合并用中间产物 |
| `<base>-full.hex` | SD + BL + App + Settings | 空片一次烧完 |

脚本内置的**关键守卫**：

```bash
APP_END=$(python3 -I tools/merge_hex.py --print-range "$APP_HEX" 2>/dev/null | awk '{print $2}')
if [ -n "$APP_END" ] && [ $((APP_END)) -gt $((0x29000)) ]; then
  echo "WARNING: application ends at 0x$APP_END, which overlaps the bootloader" \
       "region starting at 0x29000; the full-image merge will fail." >&2
fi
```

> 这里只**告警不中止**。应用一旦越过 `0x29000`，后面的 `merge_hex.py` 会因区间重叠直接
> `ERROR` 退出。看到这条 WARNING 就说明包已经废了 —— 回去减体积（关掉不用的日志后端、字体）。

注意 `settings generate` 用的是 `--family NRF52810`（不是 52811）—— 这是上游刻意的（S112 在
nRF52810/52811 上是同一 family 编码），**不要"顺手改正"**。

---

## 3. `merge_hex.py`

```bash
python3 tools/merge_hex.py -o dist/full.hex a.hex b.hex c.hex
#  →  Merged 3 file(s) -> dist/full.hex  (0x19000..0x2A3B1, 70193 bytes)

python3 tools/merge_hex.py --print-range _build/nrf52811_xxaa.hex
#  →  0x19000 0x2A3B1 70193        （start、end=末字节+1、字节数，均为十六进制带 0x 前缀）
```

> 已实测（小 hex 用例）：`--print-range` 对单字节 `0x00` 的文件输出 `0x00000 0x00001 1`。

行为约定：

- 按**绝对地址**合并（解析 `:02000004` 扩展线性地址记录）；
- 地址重复时：**值相同 → 静默通过；值不同 → `ERROR` 退出**。这条是唯一的安全网，
  不要放宽成"后者覆盖前者"；
- 空洞**不填充**（设备擦除态就是 `0xFF`，填了反而会误写）；
- `--print-range` 是 `ci_package.sh` 的体积守卫，输出格式被 `awk '{print $2}'` 依赖，改格式要同步改脚本。

为什么不用 `mergehex`：它只在 Nordic 的 nRF Command Line Tools 里，CI 装不上。本脚本无依赖、
可直接 `python3 -I` 跑。

---

## 4. `build_fonts.py` + `font.txt`

**只在 Windows 上能跑**（调 `bin/bdfconv.exe`），而且**工作目录必须是 `tools/`**：

```bat
cd tools
python build_fonts.py
```

它做的事：

1. 读 `font.txt`，抽出所有 `ord(ch) > 127` 的字，排序去重；
2. 为 `u8g2_font_wqy9_t_lunar`（ASCII `32-128`）和 `u8g2_font_wqy12_t_lunar`（ASCII `48-57`，
   只要数字）各生成一份 `.map`；
3. `bdfconv -b 0 -f 1 -M <map> -n <name> ... fonts/wenquanyi_9ptb.bdf` → 临时 `_*.c`；
4. 把两份生成物 + `fonts/u8g2_font_helvB14_tn.c` + `…18_tn.c` 合并成 `../GUI/fonts.c`；
5. 生成 `../GUI/fonts.h`（`extern ... U8G2_FONT_SECTION(...)`）；
6. 删掉临时文件。

**语义**：`font.txt` 是白名单，页面里出现的每一个汉字（节日名、节气、星期、单位…）都必须在里面，
否则屏上是空白/豆腐块。改文案（`GUI/GUI.c` 的节日表、`Lunar.c` 的字符串表）后如果加了新字，
必须重跑本脚本；否则**编译不报错、运行不报错、字就是不显示** —— 本项目最隐蔽的坑。

`GUI/fonts.c` 是生成物（约 28KB 源码，能压出十几 KB flash）。**不要手改，也不要把 `font.txt`
扩成整本字典**：192K Flash 里应用只有 `0x19000..0x29000` 这 64KB。

---

## 5. Windows bat（历史路径）

```bat
set PATH=%~dp0bin;%PATH%
make-ota-nrf52.bat <前缀> <后缀>     :: 实际拼成 %1%2.hex 作为输入
```

内部三条命令与 `ci_package.sh` 等价：`nrfutil pkg generate` → `nrfutil settings generate` →
`mergehex -m`（用 `bin/mergehex.exe`）。差别：

- bat 不做 `0x29000` 体积检查；
- bat 用 Windows 版 `nrfutil.exe`（已入库，6.x），无需 Python；
- `make-ota-nrf51.bat` 对应 nRF51（S130/S110）参数不同，别混用。

> 两条路径产出的文件名规则一致（`-ota.zip` / `-settings.hex` / `-full.hex`），
> 所以 CI 与本地可以互相替换。**新流程请用 `ci_package.sh`**，bat 只作为无 Python 环境时的退路。

---

## 6. `priv.pem`（红线）

DFU 签名私钥，已随仓库公开。**改动它 = 已出厂设备的 bootloader 会拒绝所有新固件**
（公钥烧在 bootloader 里，`sd-req/sd-id` 不变也没用）。除非你同时重烧 bootloader，否则不要碰。

同理：`bootloader/bl_nrf52811_xxaa_s112.hex` 与 `priv.pem` 是配对的，换一个就得换另一个。

---

## 7. 验证（本机没有工具链时能做什么）

本机（macOS）**没有** `arm-none-eabi-gcc` / `nrfutil` / `nrfjprog`，所以只能做静态验证：

```bash
# 1) Python 脚本语法
python3 -m py_compile tools/merge_hex.py tools/build_fonts.py

# 2) merge_hex 行为自测（下面这段已在 macOS 上跑通，退出码 0/1 符合预期）
tmp=$(mktemp -d)
printf ':01000000AA55\n:00000001FF\n' > $tmp/a.hex      # 1 字节 @0x0 = 0xAA
printf ':01000000AA55\n:00000001FF\n' > $tmp/same.hex
printf ':01000000BB44\n:00000001FF\n' > $tmp/diff.hex   # 1 字节 @0x0 = 0xBB
python3 -I tools/merge_hex.py -o $tmp/o.hex $tmp/a.hex $tmp/same.hex   # 值相同 → 成功
python3 -I tools/merge_hex.py -o $tmp/o.hex $tmp/a.hex $tmp/diff.hex   # 值冲突 → ERROR, exit 1
python3 -I tools/merge_hex.py --print-range $tmp/a.hex                 # 0x00000 0x00001 1
rm -rf $tmp
```

完整打包验证只能在 CI（`.github/workflows/build.yml`，**手动 workflow_dispatch 触发**）或
装了工具链的构建机上做：

```bash
make -f Makefile.nRF52 && bash tools/ci_package.sh _build/nrf52811_xxaa.hex dist
```

---

## 8. 禁则

1. 不换 `priv.pem`、不换 `bootloader/*.hex`（会切断老设备的 OTA 路径）。
2. 不改 `--print-range` 的输出格式而不改 `ci_package.sh`。
3. 不把 `merge_hex.py` 的重叠检测放宽成覆盖写。
4. 不手改 `GUI/fonts.c`；改字形只走 `font.txt` + `build_fonts.py`。
5. 不在 `font.txt` 里堆无关汉字（Flash 预算）。
6. 不删除 `bin/*.exe`（`.gitignore` 里有显式例外，删了 Windows 路径就断）。
7. `FW_VER` 与 `APP_VERSION` 必须同步改 —— 只改一处会让 OTA 的版本比较出现"刷不上去/刷了不生效"。
