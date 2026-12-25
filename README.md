# Operon

[English](#operon-in-english)

Operon 面向生命科学数据分析与科学计算。研究者可以在一张画布上连接算子、替换输入、保存计算图修订，再把一次分析需要的数据、代码和参数封装成计算胶囊。同行拿到胶囊后，可以在具备所需资产的计算根上独立复算，逐步对照原运行记录。

## 版本与便携包

当前开发线为 **MVP**。计算根与算子库独立构建、独立发布。下表是本源码对应的产物名称，不表示已公开发行。首次从空白画布编排示例需要本机平台的根和表格算子库。使用分发包前，请核对提供方给出的 SHA-256。

| 组件 | 发行文件 |
| --- | --- |
| Windows x64 计算根与 Studio | `operon-1.0.0-portable-windows-x86_64.zip` |
| Linux x64 计算根与 Studio | `operon-1.0.0-portable-linux-x86_64.tar.gz` |
| 表格算子库 | `operon_table_library-1.0.2-py3-none-any.whl` |
| 官方通用算子库（可选） | `operon_library-operon-seed-2.0.0-py3-none-any.whl` |
| 空间统计算子库（可选） | `operon_library-operon-spatial-1.0.1-py3-none-any.whl` |

算子按“库 ID + 库版本 + 库内唯一算子 ID”识别，例如 `tables@1.0.2:table.group`。算子没有独立版本。打包时缺少指定版本，须安装原库或明确修改计算图；系统不会自动换用其他版本。

安装可选的官方库 `operon-seed@2.0.0` 时，在 Studio 的算子库页面选择本地 wheel 并由管理员确认。新版包含 9 个统计及矩阵算子，以及 `read_table` 和 `to_csv` 两个转换算子。`read_table` 可将 CSV、TSV 和 JSON 数值表读为二维 Form。官方原库的 1,079 个算子和 111 个读取器仅供检索，不计入可运行数量。

安装可选的空间统计库 `operon-spatial@1.0.1` 后，可在画布组合计数归一化、六角网格邻接、邻域平滑、聚类和分区对照五个算子。结合通用库的表格读取和特征标准化，可按采样点 ID 对照推断分区与参考标注。参考标注只接入最后的对照步骤；调整兰德指数（ARI）衡量两种分区的一致性，并非分类准确率。

## 首次启动

将便携包解压到可写目录。将算子库 wheel 放到解压后的 `Operon` 文件夹中，在该文件夹打开终端。前两条命令仅在新根上执行一次；请私下保存命令返回的一次性密码和恢复密钥。已有账号可直接启动 Studio。

Windows（PowerShell）

```powershell
.\operon.cmd account bootstrap-token
.\operon.cmd account bootstrap
.\tables.cmd install operon_table_library-1.0.2-py3-none-any.whl
.\studio.cmd
```

Linux

```sh
./operon account bootstrap-token
./operon account bootstrap
./tables install operon_table_library-1.0.2-py3-none-any.whl
./studio
```

Studio 会打开浏览器。首次登录使用 `admin` 和刚才返回的一次性密码。接收方仅复算已打包的胶囊时可以跳过算子库安装；运行使用胶囊封存的源码和元数据。

## 用 Iris 数据完成一次分析

1. 准备带表头的 CSV。可以复制 [Iris 样本](tests/fixtures/observations/bezdekIris.data) 为 `iris.csv`，在第一行前插入下面的表头，保留全部 150 行观测。

   ```csv
   sepal_length,sepal_width,petal_length,petal_width,species
   ```

2. 在画布添加原始输入，选择文件并连接到 `table.group` 的 `csv` 输入。将 `group` 设为 `species`、`value` 设为 `petal_length`。把 `groups` 输出分别连接到 `chart.bar` 和 `report.summary`。
3. 给要保留的最终输出命名。例如将分组表命名为 `groups`、SVG 图命名为 `plot`、报告命名为 `report`。**最终结果由计算图明确指定**，每个已完成步骤的输出另有记录。
4. 保存修订，检查连接和输入，打包并预览胶囊。保存修订不保存输入文件内容；打包才会把所有输入发送到当前工作空间。请确认数据和目标可信。
5. 选择本机或已验证且获授权的 HTTPS 计算根并提交。若根开放多个计算节点，系统在可用且满足运行条件的节点中择优，综合考虑可用内存、空闲 CPU、节点状态与 GPU。环境全部就绪后才开始执行。
6. 点击运行队列中的条目，查看回执、进度、各步输出和命名结果。用原胶囊复算会产生新记录；换数据则重新选择输入，调整参数后另行打包。

## 跨根复算与限制

通过“下载文件”分别保存胶囊计划与运行记录。接收方打开胶囊、核验并确认导入，提交独立运行后选择原记录进行比对。摘要匹配说明内容一致，不证明外部记录的来源。胶囊包含原始数据和可执行源码，请仅与获授权的接收方共享，并仅运行可信来源的胶囊。

表格库的第四个算子 `table.m49_region` 需要单独的 `m49-regions.csv` 资产。资产缺失时，由管理员按资产计划补齐并校验，再运行原胶囊。画布当前的输入总量上限为 1 MiB（含 JSON）。Form 跨格式读取和旧算子集的测试不代表所有旧算子都可在当前胶囊中执行。回环网络和模拟调度测试不构成独立多机或真实 Slurm 集群验收。

## 源码与验证

在仓库根目录使用 Python 3.11 或更新版本的独立虚拟环境。以下命令运行文档边界检查及部分离线回归。公开样本包括 Iris、Abalone 和森林面积数据，详见[数据来源与署名](THIRD_PARTY_NOTICES/observations.txt)。

```sh
python -m pip install -e ".[dev]"
python scripts/check_docs.py --strict
python -m pytest -q tests/test_iris_table_capsule.py tests/test_table_observations.py tests/test_analysis_placement.py tests/test_analysis_exchange_flow.py
```

唯一产品规范为[七份签署协议](docs/protocol/README.md)。源码采用 [Apache-2.0](LICENSE)，另见 [NOTICE](NOTICE) 和[第三方声明](THIRD_PARTY_NOTICES/)。

---

# Operon in English

[中文](#operon)

Operon is a workspace for life science data analysis and scientific computing. Researchers connect operators on one canvas, replace inputs, save graph revisions, and package the data, code and parameters for an analysis into a computation capsule. A colleague can rerun that capsule independently on a root with the required assets and compare each step with the original run record.

## Versions and portable packages

The current development line is an **MVP**. The root and table operator library are built and released separately. These filenames identify the artifacts for this source tree, not a public release announcement. To build the example from a blank canvas, use the root for your platform and the table library. Check the distributor’s SHA-256 digests before using the packages.

| Component | Release file |
| --- | --- |
| Windows x64 root and Studio | `operon-1.0.0-portable-windows-x86_64.zip` |
| Linux x64 root and Studio | `operon-1.0.0-portable-linux-x86_64.tar.gz` |
| Table operator library | `operon_table_library-1.0.2-py3-none-any.whl` |
| Official general-purpose library (optional) | `operon_library-operon-seed-2.0.0-py3-none-any.whl` |
| Spatial statistics library (optional) | `operon_library-operon-spatial-1.0.1-py3-none-any.whl` |

An operator is identified by its library ID, library version and ID within that release, for example `tables@1.0.2:table.group`. Operators have no separate version. If the required release is missing at build time, install it or explicitly edit the graph. No other version is substituted.

To install the optional official library `operon-seed@2.0.0`, select the local wheel on the Studio libraries page and confirm as an administrator. It provides nine statistics and matrix operators plus two converters, `read_table` and `to_csv`. `read_table` reads CSV, TSV and JSON numeric tables into a two-dimensional Form. The original catalog’s 1,079 operators and 111 readers are for reference only and do not count toward the runnable total.

The optional spatial statistics library `operon-spatial@1.0.1` adds five operators for count normalization, hexagonal grid adjacency, neighborhood smoothing, clustering and partition comparison. Combine them with table reading and feature scaling from the general-purpose library to compare inferred domains with reference labels by spot ID. Connect reference labels only to the last comparison step. The adjusted Rand index (ARI) measures agreement between partitions, not classification accuracy.

## First launch

Extract the portable archive into a writable directory. Place the library wheel inside the extracted `Operon` folder and open a terminal there. Run the first two commands only once on a new root. Keep the returned one-time password and recovery secret private. If you already have an account, you can start Studio directly.

Windows (PowerShell)

```powershell
.\operon.cmd account bootstrap-token
.\operon.cmd account bootstrap
.\tables.cmd install operon_table_library-1.0.2-py3-none-any.whl
.\studio.cmd
```

Linux

```sh
./operon account bootstrap-token
./operon account bootstrap
./tables install operon_table_library-1.0.2-py3-none-any.whl
./studio
```

Studio opens in a browser. Sign in for the first time with `admin` and the one-time password returned above. Recipients who only rerun a frozen capsule can skip the library installation: execution uses the source and metadata inside the capsule.

## Analyze Iris data

1. Prepare a CSV with a header. Copy the [Iris sample](tests/fixtures/observations/bezdekIris.data) to `iris.csv` and insert this header above the first line, retaining all 150 observations.

   ```csv
   sepal_length,sepal_width,petal_length,petal_width,species
   ```

2. Add a raw input on the canvas. Select the file and connect it to the `csv` input of `table.group`. Set `group` to `species` and `value` to `petal_length`. Connect the `groups` output to both `chart.bar` and `report.summary`.
3. Name the outputs to retain as final results. For example, name the grouped table `groups`, the SVG chart `plot`, and the report `report`. **The graph explicitly defines the final result.** The output of each completed step is recorded separately.
4. Save a revision, check the connections and inputs, then build and preview the capsule. Saving a revision does not store input file contents. Building sends all inputs to the current workspace. Confirm that the data and destination are trusted.
5. Submit locally or to a verified HTTPS root you are authorized to use. If a root offers several compute nodes, the highest-scoring eligible node is selected based on available memory, idle CPUs, node state and GPUs. Execution begins only after all environments are ready.
6. Select a run in the queue to see its receipt, progress, step outputs and named results. Rerunning the same capsule creates a separate record. To analyze new data, reselect the input, adjust parameters and build a new capsule.

## Rerunning on another root and limitations

Use **Download files** to save the capsule plan and run record separately. The recipient opens the capsule, verifies and confirms the import, submits an independent run and selects the original record for comparison. Matching digests show content equality, not the provenance of an external record. Capsules contain raw data and executable source. Share them only with authorized recipients and run capsules only from trusted sources.

The fourth table operator, `table.m49_region`, requires a separate `m49-regions.csv` asset. If assets are missing, an administrator must supply and verify them according to the asset plan before rerunning the original capsule. The canvas currently limits total inputs to 1 MiB including JSON. Tests of cross-format Form readers and legacy operators do not mean that every legacy operator runs in the current capsule runtime. Loopback and simulated scheduler tests are not acceptance tests on independent hosts or a live Slurm cluster.

## Source and verification

Use a dedicated Python 3.11 or newer virtual environment at the repository root. The commands below check the documentation boundary and run selected offline regressions. Public samples include Iris, Abalone and forest area data; see [data sources and attribution](THIRD_PARTY_NOTICES/observations.txt).

```sh
python -m pip install -e ".[dev]"
python scripts/check_docs.py --strict
python -m pytest -q tests/test_iris_table_capsule.py tests/test_table_observations.py tests/test_analysis_placement.py tests/test_analysis_exchange_flow.py
```

The [seven signed protocols](docs/protocol/README.md) are the sole product specification. The source is licensed under [Apache-2.0](LICENSE); see also [NOTICE](NOTICE) and [third-party notices](THIRD_PARTY_NOTICES/).
