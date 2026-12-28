# Operon

[English](#operon-in-english)

Operon 面向生命科学数据分析与科学计算。研究者可以在一张画布上连接算子、替换输入、保存计算图修订，再把一次分析需要的数据、代码和参数封装成计算胶囊。同行拿到胶囊后，可以在具备所需资产的计算根上独立复算，逐步对照原运行记录。

**[下载最新版](https://github.com/lovegavin/Operon/releases/latest)**　·　[中文教程](https://github.com/lovegavin/Operon/releases/latest/download/Operon-zh-CN.html)　·　[入门示例](https://github.com/lovegavin/Operon/releases/latest/download/Operon-Quickstart.zip)

| 从这里开始 | 下载同一发行版的文件 |
| --- | --- |
| Windows x64 | [安装程序](https://github.com/lovegavin/Operon/releases/latest/download/operon-1.0.0-setup-windows-x86_64.exe) 或 [便携版](https://github.com/lovegavin/Operon/releases/latest/download/operon-1.0.0-portable-windows-x86_64.zip) |
| Linux x64 | [便携版](https://github.com/lovegavin/Operon/releases/latest/download/operon-1.0.0-portable-linux-x86_64.tar.gz) |
| 运行示例必需 | [独立 Python 运行时](https://github.com/lovegavin/Operon/releases/latest/download/cpython-3.12.16-linux-windows-x86_64.zip) 和 [表格算子库](https://github.com/lovegavin/Operon/releases/latest/download/operon_table_library-1.4.0-py3-none-any.whl) |

下载教程并用浏览器打开。先按 [SHA-256 清单](https://github.com/lovegavin/Operon/releases/latest/download/SHA256SUMS.txt) 核对文件。按教程添加运行时、安装表格库并导入示例图。两组均值应为 3 和 7。其他算子库按需单独安装。复算已有胶囊仍需在执行端准备声明的资产。

[八项协议](docs/protocol/README.md) 是唯一产品规范。源码采用 [Apache-2.0](LICENSE)，另见 [NOTICE](NOTICE) 和[第三方声明](THIRD_PARTY_NOTICES/)。

---

# Operon in English

[中文](#operon)

Operon is a workspace for life science data analysis and scientific computing. Researchers connect operators on one canvas, replace inputs, save graph revisions, and package the data, code and parameters for an analysis into a computation capsule. A colleague can rerun that capsule independently on a root with the required assets and compare each step with the original run record.

**[Download the latest release](https://github.com/lovegavin/Operon/releases/latest)**　·　[English guide](https://github.com/lovegavin/Operon/releases/latest/download/Operon-en.html)　·　[Starter files](https://github.com/lovegavin/Operon/releases/latest/download/Operon-Quickstart.zip)

| Start here | Choose files from the same release |
| --- | --- |
| Windows x64 | [Installer](https://github.com/lovegavin/Operon/releases/latest/download/operon-1.0.0-setup-windows-x86_64.exe) or [portable ZIP](https://github.com/lovegavin/Operon/releases/latest/download/operon-1.0.0-portable-windows-x86_64.zip) |
| Linux x64 | [Portable archive](https://github.com/lovegavin/Operon/releases/latest/download/operon-1.0.0-portable-linux-x86_64.tar.gz) |
| Required for the example | [Independent Python runtime](https://github.com/lovegavin/Operon/releases/latest/download/cpython-3.12.16-linux-windows-x86_64.zip) and [table library](https://github.com/lovegavin/Operon/releases/latest/download/operon_table_library-1.4.0-py3-none-any.whl) |

Download the guide and open it in a browser. Verify the files against [SHA-256 checksums](https://github.com/lovegavin/Operon/releases/latest/download/SHA256SUMS.txt). Follow the guide to add the runtime, install the table library and import the starter graph. The two group means should be 3 and 7. Install other libraries as needed. Replaying a capsule still requires its declared assets on the executing root.

The [eight signed protocols](docs/protocol/README.md) are the sole product specification. The source is licensed under [Apache-2.0](LICENSE). See [NOTICE](NOTICE) and [third-party notices](THIRD_PARTY_NOTICES/).
