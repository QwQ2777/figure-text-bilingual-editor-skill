# 科研绘图·文字修正与中英双语排版 Skill 提交说明

**Skill 名称**：`figure-text-bilingual-editor`（G04：科研绘图｜文字修正与中英双语排版）

---

## 一、好任务（问题定义、场景边界与价值）

科研配图进入投稿、答辩或中文/双语汇报阶段时，文字标签的修订是最容易“牵一发而动全身”的高频痛点：

1. **错别字、科学符号与单位错误频发**：原图常出现拼写错误（如 `Smaple`、`Incubaton`、`Flourescence`）、缺失希腊/数学符号与上下标（如 `uM`/`degC`/`+/-`/`CO2`/`10-6` 误代 `μM`/`°C`/`±`/`CO₂`/`10⁻⁶`）。
2. **长标签替换与双语排版极易失衡**：短标签替换为含实验条件的完整长标签，或制作中英双语版本时，极易出现字号失衡、数字与单位被硬拆成两行（如 `37` 与 `°C` 分行）、孤立左括号留在行尾、文字溢出边框或遮挡相邻图形。
3. **语言版本串味与非目标图形被篡改**：调用生图模型修图时，常见两大事故——仅因任务提示词是中文就把要求“保持英文”的图误翻成中文，以及修改局部文字时连带把原图的曲线、箭头、颜色或非目标标注改走样；部分模型还会为了省空间擅自删掉科学限定语。

**适用边界**：本 Skill 面向中英双语（`en` / `zh` / `bilingual_zh_en` / `bilingual_en_zh`）及给定准确替换文本/对照表的科研配图修订；**不自行决定未给定的专业术语翻译，绝不删减科学限定语，绝不擅自改变非目标图形与逻辑关系，也不输出案例未要求的额外语言版本**。

---

## 二、好作品（Skill 架构、工作流与核心判断规则）

本提交包全部为纯 UTF-8 文本资源，围绕 **“文字与符号锁定 → 碰撞安全排版规划 → 双轨执行（生图提示词锁 + 确定性 SVG/光栅像素冻结修补）→ 10 项不变量独立验真”** 组织：

1. **预算感知 6 阶段执行手册（`SKILL.md`）**：
   - 严格适配 DeepSeek Harness（`/input/case.json`、`task.md`、`environment/resources.yaml`、`/app/work`、`/app/output`、64 请求 / 900s 预算），涵盖 Phase 0 输入只读快照与字体/工具探测 → Phase 1 锁定 `label_spec.json` 与排版规划 → Phase 2 双轨执行 → Phase 3 `result.json` 检查点 → Phase 4 10 项不变量核验与人工视觉校对 → Phase 5 溯源交付。
2. **五大核心脚本（`scripts/`）**：
   - `scripts/inspect_text_case.py`：只读快照 `/input/` 并计算 SHA-256，解析 `case.json`、`output_contract`、`environment/resources.yaml`、已有 SVG 文本或光栅图分辨率、对照表，并自动探测生图 API、OCR 工具与系统已安装的中英文字体。
   - `scripts/plan_bilingual_layout.py`：
     - **原子科学词元与平衡换行**：正则锁定“数值+单位”（如 `50 μM`、`37 ± 0.2 °C`、`10⁻⁶ mol/L`、`pH 7.4`、`n = 3`）和前置括号 `(`/`（`，杜绝数字与单位断行或孤立左括号悬空；对长标签采用平衡折行并按需在 `[min_font_px, base_font_px]` 内柔和缩字号，绝不截断科学限定语。
     - **语言锁与双语层级**：强制校验 `en` 零中文泄露、双语主次层级（主语言粗体 `1.0x` + 次语言 `0.85x` 中性深灰），并在渲染前完成标签间及障碍物 AABB 碰撞检测。
   - `scripts/compile_edit_prompt.py`（Track A：面向生图/修图模型的 6 段式精准冻结提示词编译器）：
     - 输出 `EDIT_SCOPE_AND_FREEZE_LOCK`、`LANGUAGE_VERSION_LOCK`（含防提示词中文泄露硬规则）、`VERBATIM_LABEL_REPLACEMENT_TABLE`（逐项附带 `U+03BC`、`U+00B1`、`U+00B0`、`U+2082` 等显式 Unicode 码位标注与确切换行位置）、`TYPOGRAPHY_AND_COLLISION_RULES`、`NEGATIVE_CONSTRAINTS`，并支持 `--failed-audit` 针对性生成第二轮局部修复提示词（`ITERATIVE_REPAIR_PATCH_MODE`）。
   - `scripts/apply_text_layout.py`（Track B：确定性 SVG 替换 + 像素冻结光栅局部修补引擎）：
     - `svg_patch`：仅替换目标 `<text>` 为多行双语 `<tspan>`，保持所有非目标 SVG 图形字节级不变，并渲染高分辨率 PNG 预览。
     - `raster_patch`：在已有 PNG/JPG 上严格冻结目标标注框外 **100.0%** 像素，框内自动采样边缘中位数背景色无缝融合，并以中英+科学上下标多字体回退渲染清晰文字，同时生成 `label_checklist.json`、`label_checklist.md` 与 `edit_manifest.json`。
   - `scripts/verify_text_edits.py`（独立 10 项不变量核验器 `T1`–`T10`）：直接读取磁盘产物独立校验：`T1` 逐字/数字/科学符号准确、`T2` 零限定语删减、`T3` 严格语言版本合规与无多余语言文件、`T4` 排版与不断行单位规范、`T5` 零重叠与画布边界、`T6` 非目标图形零变动（SVG 非目标树哈希一致或光栅框外像素差分 `unchanged_pct >= 99.5%`）、`T7` PNG/SVG 完整性、`T8` 标签核对清单完整性、`T9` `result.json` 合同校验、`T10` SHA-256 溯源一致性。
3. **模板、排版规范与合成示例（`templates/`、`references/`、`examples/synthetic_bilingual_case/`）**：提供可直接复用的 `label_spec` / `label_checklist` / `result_contract` 模板、科学符号与双语排版规范，以及包含错字/符号/长标签/双语与纯英文双场景的最小合成样例。

---

## 三、好效果（离线合成自测验证与已知边界）

> **诚实说明**：以下验证结果全部来自提交前的**本地离线合成自测**（`scripts/run_self_test.py`，基于 `examples/synthetic_bilingual_case/` 合成数据在隔离临时目录运行，不代表官方隐藏测试集得分）。

运行 `python3 -B scripts/run_self_test.py` 全部 5 组测试通过，并对渲染出的 PNG 进行了人工视觉检查：

1. **中英双语 SVG 修正全流程（Test 1 — PASS）**：修正 `Smaple`→`Sample`、`Incubaton`→`Incubation`、`Flourescence`→`Fluorescence` 及 `μM`、`CO₂`、`± 0.2 °C`、`10⁻⁶ mol/L` 与长限定语，`verify_text_edits.py --require-result-json --strict` 达成 **10/10 PASS**（非目标 SVG 树 SHA-256 100% 一致）。
2. **严格英文版防语言泄露验证（Test 2 — PASS）**：在纯英文模式（`target_language="en"`）下，达成 **10/10 PASS**，无任何中文字符泄露且输出目录仅含请求的单一语言图稿。
3. **光栅 PNG 像素冻结局部修补验证（Test 3 — PASS）**：对合成错误光栅 PNG 执行 `raster_patch` 局部双语修补，达成 **10/10 PASS**，其中 `T6` 实测目标框外区域 **`unchanged_pct = 100.0%`、`outside_max_abs_diff = 0`**（框外零像素漂移）。
4. **Track A 6 段式生图冻结提示词与二轮修复提示词验证（Test 4 — PASS）**：验证提示词完整输出 5 段基础锁及显式 Unicode 码位提示（`U+03BC`、`U+00B1`），并在传入失败审计报告后自动生成聚焦失败标签的 `ITERATIVE_REPAIR_PATCH_MODE`。
5. **对抗性篡改检出验证（Test 5 — PASS）**：人为注入符号退化（`50 μM`→`50 uM`）、英文图泄露中文（`"中文误译"`）、多余未请求 PNG、修改非目标蓝色边框颜色后，`verify_text_edits.py --strict` 准确拦截并报 **`T1`、`T2`、`T3`、`T6`、`T10` 失败**。
6. **人工视觉复查与迭代改进**：首轮视觉检查发现了两个实际排版问题——部分中文字体缺少 `U+2082`/`U+207B` 导致上下标方块，以及左括号 `(` 偶发悬停在行尾；现已在 `apply_text_layout.py`（Matplotlib 渲染层自动为上下标启用内置 DejaVu mathtext + 中文字体分层渲染）与 `plan_bilingual_layout.py`（前置括号绑定下词元 + 粗体中文宽度修正）中彻底修复，复查 3 张渲染 PNG（双语 SVG、纯英 SVG、光栅局部修补双语图）均字迹锐利、上下标与中文均无缺字、无遮挡、无补丁接缝。
7. **已知限制**：Track B 光栅局部修补（`raster_patch`）适用于纯色或近似平滑背景区域；当待修改文字直接压在复杂渐变、照片纹理或密集数据曲线之上时，仍应以 Track A 生图/修图模型编辑为主、配合人工视觉复核与局部二次修补。
