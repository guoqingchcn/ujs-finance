# 🧾 本地离线报销工具

> 🏫 **面向任意高校开箱即用**的 Windows 本地离线报销与台账工具  
> 🔒 **100% 本地离线运行** · 无需登录云端 · 发票原件、台账数据与审核记录全部留在自己电脑

[![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11%20x64-0078D6?logo=windows)](#)
[![Offline](https://img.shields.io/badge/Mode-100%25%20%E6%9C%AC%E6%9C%BA%E7%A6%BB%E7%BA%BF-08765b)](#)
[![Multi-University](https://img.shields.io/badge/%E5%A4%9A%E9%AB%98%E6%A0%A1-%E9%85%8D%E7%BD%AE%E5%8C%85%E4%B8%80%E9%94%AE%E5%AF%BC%E5%85%A5-2858cf)](#多高校学校配置与-ai-配置包)
[![GitHub](https://img.shields.io/badge/GitHub-guoqingchcn%2Fujs--finance-181717?logo=github)](https://github.com/guoqingchcn/ujs-finance)

> ⚠️ **重要提示：发票录入后，请人工再次核实。** 识别结果与规则提醒仅供报销前核对参考，实际提交、审核与入账仍在学校财务系统中完成。本项目为独立开源工具，非任何高校官方系统。

🧭 **快速导航**：
            [✨ 核心特性](#-核心特性) 
            [🖥️ 界面预览（全脱敏演示）](#️-界面预览全脱敏演示) 
             [🚀 快速开始](#-快速开始) 
             [🏫 多高校学校配置与 AI 配置包](#-多高校学校配置与-ai-配置包) 
             [📂 目录结构与打包](#-目录结构与发行版打包) · [🧪 开发测试](#-开发与测试)

---

## ✨ 核心特性

- 📥 **多格式离线发票识别**：批量拖入 PDF、JPG、PNG、WebP、BMP 或整层子文件夹；文字型 PDF 精准坐标提取，扫描件/照片自动启用内置离线中文 OCR + 数电票二维码辅助校验，也支持手动录入。
- 🗂️ **自动归档 + 空格高清快览**：导入原件自动按 `发票/YYYY年/M.D/名目/` 归档去重，修改费用分类后自动归位；在工作区、台账、附件、体检、申请单页面按 **空格键** 即可高清快览、翻页、缩放与平移。
- 📝 **灵活 Word 出入库单引擎**：兼容传统 2 表 10 列模板，同时支持任意高校 **单表 / 双表**、**6~10 列动态表头识别**与 `{{school}}`/`{{project}}`/`{{date}}`/`{{totalUpper}}` 占位符，内置「下载通用空白模板（.docx）」。
- 📋 **多高校申请单解析 + 手动批量登记**：内置通用高校报销申请单 PDF 适配器（支持多系统字段别名与无网格线版式）；遇到扫描件或特殊版式时，可用「手动新建申请单」从本机台账筛选勾选一键批量登记与退单重提。
- 🏫 **独立「学校配置」+ AI Agent 提示词**：顶部导航栏独立入口，支持学校名称、标准税号、抬头别名、科研/受限经费号前缀、五档采购阈值、自定义附件清单（`requiredDocs`）、本校指南 PDF 与 `toc.json` 目录；内置 **一键复制 AI Agent 提示词**，让用户自己的 Agent 整理本校制度并打包 `.zip` 配置包给全校课题组复用。
- 📊 **通用 Excel 关联 + 一键导出台账**：同时支持普通 `.xlsx` 与带宏 `.xlsm`（保留宏不执行、写入前自动备份），支持自定义工作表与列映射或一键生成空白通用清单；发票管理支持按 **发票分类 / 状态 / 月份 / 关键词** 组合筛选并一键导出 **Excel (`.xlsx`)** 或 **CSV（UTF-8 BOM）**。

---

## 🖥️ 界面预览


### 1️⃣ 报销工作台（首页）
顶部导航栏清晰分区（含独立 **「学校配置」** 入口），一屏掌握台账发票、待提交、已提交、已退回数量与退单待办，底部附开源仓库快捷入口。

[![报销工作台首页：业务入口、台账统计、退单提醒与指南卡片](docs/screenshots/dashboard.png)](docs/screenshots/dashboard.png)

### 2️⃣ 材料出入库（识别核对 · 标红预警 · 导出 Word）
左中右三栏并排：左侧按「全部 / 待复核 / 标红」快速筛选，中间预览高清原票与红黄核对提示（如单张超结算起点、抬头/税号/化工提醒），右侧核对品名、数量、单价、金额并记忆商品简称与分类。

[![材料出入库页面：左侧票据列表、中间模拟发票预览与标红提示、右侧明细编辑](docs/screenshots/materials.png)](docs/screenshots/materials.png)

### 3️⃣ 报销申请（PDF 自动解析 & 手动批量登记）
支持导入学校财务系统下载的报销单 PDF，也支持点击 **「手动新建申请单」** 按关键词、状态或未关联单号筛选本机台账发票，一键批量关联登记并记录完整状态变更日志。

[![报销申请页面：支持导入申请单 PDF 或手动新建申请单从台账批量勾选关联](docs/screenshots/application.png)](docs/screenshots/application.png)

### 4️⃣ 发票管理（分类筛选 · 批量导出出入库单 / 删除 · 导出 Excel / CSV）
新增 **「全部分类」** 下拉筛选（位于「全部状态」前），表格依次展示 **复选框、发票号码、项目名称、价税合计、该销售方当日合计、录入次数、状态与编辑、分类、课题、最近录入、操作**；勾选多条记录即可一键 **「批量导出出入库单」** 或 **「批量删除」**（移入回收站可恢复），选中行按空格键预览归档原件，支持一键导出筛选结果为 `.xlsx` 或 UTF-8 BOM `.csv`。

[![发票管理页面：复选框多选、项目名称列、分类筛选、批量导出出入库单与批量删除](docs/screenshots/ledger.png)](docs/screenshots/ledger.png)

### 5️⃣ 独立「学校配置」与 AI 一键生成配置包
点击顶部 **「学校配置」** 即可完成本校初始化：配置抬头别名、经费前缀、五档采购合同阈值与 `requiredDocs` 附件清单；可 **一键复制提示词** 交给自己的 AI Agent 整理本校指南并打包 `.zip` 配置包，容错导入，缺少部分可选文件或字段也不会影响程序运行。

[![学校配置弹窗：多高校规则参数、自定义附件清单、AI Agent 配置包提示词与模板管理](docs/screenshots/school-config.png)](docs/screenshots/school-config.png)

---

## 🚀 快速开始

1. **📥 下载解压**：在 Windows 10 / 11 x64 电脑上下载并解压本仓库（或发行版 ZIP）至可写短路径（例如 `D:\报销工具`）。
2. **▶️ 双击启动**：双击主目录的 **`启动填表.cmd`**。
   - 源码版首次启动会自动下载并校验 `app/requirements-win64.lock` 中锁定的 Python 运行环境与离线识别模型，完成后即可**完全断网离线使用**。
   - 离线发行版开箱即用，无需联网。
3. **🏫 初始化本校配置**：点击顶部 **「学校配置」**，填入本校名称、标准购买方税号（源码版不预填真实税号），或点击 **「导入学校配置包」** 一键载入本校 `.zip`。
4. **⚡ 开始处理发票**：
   - 在「材料出入库」拖入发票或整个文件夹，核对后点击右上角 **「体检与导出」** 生成 Word 出入库单；
   - 在「报销申请」导入申请单 PDF 或「手动新建申请单」追踪提交、退回与到账进度；
   - 随时按 **空格键** 快览发票原件，遇到环境问题可双击 **`环境自检.cmd`**。

📖 更完整的操作手册、快捷键与模板说明请参阅 👉 [**使用说明文档**](docs/使用说明.md)。

---

## 🏫 多高校学校配置与 AI 配置包

一所高校只需由一位同学或老师整理一次，即可打包为 `学校配置包-XX大学.zip` 分享给全校课题组一键复用：

1. 点击顶部 **「学校配置」 → 「复制 AI 生成配置包提示词」**；
2. 将提示词粘贴到你常用的 AI Agent（如 Codex、Claude、Cursor、ChatGPT、Kimi、DeepSeek 等），并附上你能找到的本校材料（**除学校名称外全为可选，缺项不影响程序运行**）：
   - 📄 本校财务处《日常业务报销指南》PDF 或官网链接（可选）；
   - 🧾 任意一张本校抬头的电子发票（用于提取 15~20 位标准税号与抬头别名，可选）；
   - 📑 本校官方《材料出入库单 / 验收单》空白 `.docx` 模板（可选，未提供时自动使用内置通用模板）；
   - 📚 差旅/会议/接待/采购管理办法或经费编号规则说明（可选）。
3. Agent 会按标准 Schema 生成 `.zip` 配置包，并列出 **「已生效内容」** 与 **「还差哪些可选信息」**；
4. 回到工具点击 **「导入学校配置包」** 即可生效，导入时会自动提示暂缺的可选信息，日后随时补充。

---

## 📂 目录结构与发行版打包

```text
ujs-finance/
├── 🚀 启动填表.cmd                 # Windows 一键启动入口
├── 🩺 环境自检.cmd                 # 离线环境与模型自检
├── 📁 app/                        # 核心后端、前端与单元测试
│   ├── app.py                     # 本地 HTTP 服务、配置包与台账导出接口
│   ├── invoices.py / ingest.py    # 发票解析、二维码核对与附件过滤
│   ├── archive.py                 # 按「发票/YYYY年/M.D/名目/」自动归档
│   ├── applications.py            # 通用高校申请单 PDF 适配器
│   ├── forms.py                   # 传统双表 + 通用灵活单/双表 Word 模板引擎
│   ├── excel_link.py / .js        # .xlsx/.xlsm 通用关联、列映射与台账导出
│   ├── ledger.py                  # 本地 SQLite 台账、学校配置与两层规则
│   ├── guide.js / review.js       # 两层可配置规则引擎与红黄预警
│   ├── quicklook.js / onboarding.js # 空格高清快览与分步引导
│   ├── build_share.py             # 白名单发行版打包器（支持 generic / ujs）
│   ├── updater.py / version.json  # 白名单安全更新器（自动备份 + 自检回滚）
│   └── self_check.py              # 离线自检脚本
└── 📁 docs/
    ├── 📖 使用说明.md              # 完整使用手册
    ├── 📄 江苏大学材料出入库模板.docx # 已清除个人元数据的示例空白模板
    └── 🖼️ screenshots/            # 全脱敏模拟数据界面截图
```

### 📦 构建干净发行版

使用 `app/build_share.py` 可基于白名单产出纯净安装包（自动排除本机数据库、发票原件、个人配置和 Excel 文件）：

```powershell
cd app
# 面向任意高校公开发布的通用中性版（不含特定高校版权 PDF 与专属模板）
python -X utf8 -B build_share.py D:\dist --edition generic
```

> 🔐 **数据安全提醒**：本机台账与备份保存在 `docs/data/`，学校配置在 `docs/school-config/`，归档原件在 `发票/`。分享工具给他人时请务必发送干净的发行版 ZIP，切勿直接打包个人使用过的工作目录。

---

## 🔄 如何安全更新本地版本

更新前请先关闭正在运行的 `启动填表.cmd` 窗口，然后任选以下方式之一：

- 🌐 **联网一键更新（推荐）**：直接双击主目录的 `检查更新.cmd`，自动从 GitHub 拉取最新程序文件。
- 📦 **离线拖入更新（校园网/无直连 GitHub 时）**：用浏览器从仓库下载最新 `.zip` 代码包，直接把 `.zip` 文件**拖到 `检查更新.cmd` 图标上**即可完成更新。
- 🛡️ **零数据风险保障**：
  - 仅按白名单更新程序代码，**绝不触碰**本机台账（`docs/data/`）、学校配置（`docs/school-config/`）、归档发票（`发票/`）、Excel 清单和离线运行时（`app/runtime/`）。
  - 覆盖前自动备份旧版程序到 `app/.update-backup/`，更新后自动运行 `self_check.py` 环境自检；如自检未通过则**自动回滚**。
  - 需要手动回滚时，可在 `app` 目录运行 `.\runtime\python.exe -X utf8 -B updater.py --rollback`。

---

## 🧪 开发与测试

在 Python 3.12 环境安装 `app/requirements-win64.lock` 依赖，前端使用 Node.js 20+：

```powershell
cd app
# 1. 环境自检（默认模式 & 中性无指南模式）
python -X utf8 -B self_check.py

# 2. 前端规则、空格快览、分步引导与学校配置测试
node --test test_guide.cjs test_review.cjs test_quicklook.cjs test_onboarding.cjs test_school_config.cjs

# 3. 后端归档、申请单、模板引擎、Excel 关联、台账导出、安全更新与多高校解耦测试
python -X utf8 -B -m unittest test_archive.py test_applications.py test_workflow.py test_excel.py test_forms.py test_decoupling.py test_updater.py test_scan.py
```

---

## ⭐ 开源与反馈

- 仓库地址：[https://github.com/guoqingchcn/ujs-finance](https://github.com/guoqingchcn/ujs-finance)
- 欢迎高校同学与课题组提交 Issue 反馈外校申请单版式、Word 模板适配建议，或分享脱敏后的高校配置经验！

---

## ☕ 赞赏支持

如果这个工具帮你省下了整理发票、填出入库单和核对报销的时间，欢迎微信扫码请作者喝杯咖啡，感谢支持！❤️

<p align="center">
  <img src="app/sponsor.jpg" alt="微信赞赏码" width="220" />
</p>
