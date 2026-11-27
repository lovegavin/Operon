"""Download the real open datasets for T28 into input/.

python fetch_data.py --dry-run | (no args) | --force
No synthetic substitution: failures are reported and the script exits non-zero.
Every entry is a real public file; the URL was checked (HTTP 200/206, not an HTML
error page) before it was written here. Success and failure lines are appended to
logs/fetch.log with byte counts and sha256 prefixes.
"""
import argparse
import datetime
import hashlib
import json
import pathlib
import sys
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
INPUT = HERE / "input"
LOG = HERE / "logs" / "fetch.log"
DATASETS = [
 {
  "name": "PDB 结构 (1CRN)",
  "url": "https://files.rcsb.org/download/1CRN.pdb",
  "format": "PDB",
  "size": "49 KB",
  "license": "CC0 1.0",
  "citation": "RCSB PDB 1CRN",
  "filename": "1crn.pdb",
  "note": "上游 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "mmCIF 结构 (1CRN)",
  "url": "https://files.rcsb.org/download/1CRN.cif",
  "format": "mmCIF",
  "size": "69 KB",
  "license": "CC0 1.0",
  "citation": "RCSB PDB 1CRN",
  "filename": "1crn.cif",
  "note": "上游 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "FASTA 序列 (1IEP)",
  "url": "https://www.rcsb.org/fasta/entry/1IEP",
  "format": "FASTA",
  "size": "378 B",
  "license": "CC0 1.0",
  "citation": "RCSB PDB 1IEP",
  "filename": "1iep.fasta",
  "note": "上游 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "FCS 流式 (flowCore)",
  "url": "https://raw.githubusercontent.com/RGLab/flowCore/master/inst/extdata/0877408774.B08",
  "format": "FCS",
  "size": "159 KB",
  "license": "flowCore/Bioconductor package data",
  "citation": "RGLab flowCore",
  "filename": "flowcore_0877408774_b08.fcs",
  "note": "RGLab/flowCore 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "HDF5 表达矩阵 (Visium)",
  "url": "https://raw.githubusercontent.com/scverse/squidpy/main/tests/_data/filtered_feature_bc_matrix.h5",
  "format": "H5",
  "size": "36 KB",
  "license": "10x Genomics public dataset",
  "citation": "squidpy tests/_data",
  "filename": "visium_filtered_feature_bc_matrix.h5",
  "note": "scverse/squidpy 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "CSV spot 坐标 (Visium)",
  "url": "https://raw.githubusercontent.com/scverse/squidpy/main/tests/_data/spatial/tissue_positions_list.csv",
  "format": "CSV",
  "size": "3.7 KB",
  "license": "10x Genomics public dataset",
  "citation": "squidpy tests/_data",
  "filename": "visium_tissue_positions_list.csv",
  "note": "scverse/squidpy 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "JSON 缩放系数 (Visium)",
  "url": "https://raw.githubusercontent.com/scverse/squidpy/main/tests/_data/spatial/scalefactors_json.json",
  "format": "JSON",
  "size": "179 B",
  "license": "10x Genomics public dataset",
  "citation": "squidpy tests/_data",
  "filename": "visium_scalefactors_json.json",
  "note": "scverse/squidpy 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "PNG 组织切片 (Visium)",
  "url": "https://raw.githubusercontent.com/scverse/squidpy/main/tests/_data/spatial/tissue_hires_image.png",
  "format": "PNG",
  "size": "20 KB",
  "license": "10x Genomics public dataset",
  "citation": "squidpy tests/_data",
  "filename": "visium_tissue_hires_image.png",
  "note": "scverse/squidpy 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "H5AD (squidpy 参考)",
  "url": "https://raw.githubusercontent.com/scverse/squidpy/main/tests/_data/ligrec_pvalues_reference.h5ad",
  "format": "H5AD",
  "size": "36 KB",
  "license": "BSD-3-Clause",
  "citation": "squidpy tests/_data",
  "filename": "ligrec_pvalues_reference.h5ad",
  "note": "scverse/squidpy 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "CSV 表格 (pandas tips)",
  "url": "https://raw.githubusercontent.com/pandas-dev/pandas/main/pandas/tests/io/data/csv/tips.csv",
  "format": "CSV",
  "size": "7.9 KB",
  "license": "BSD-3-Clause",
  "citation": "pandas tests/io/data",
  "filename": "pandas_tips.csv",
  "note": "pandas-dev/pandas 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "XLSX 工作簿 (pandas)",
  "url": "https://raw.githubusercontent.com/pandas-dev/pandas/main/pandas/tests/io/data/excel/test1.xlsx",
  "format": "XLSX",
  "size": "12 KB",
  "license": "BSD-3-Clause",
  "citation": "pandas tests/io/data",
  "filename": "pandas_test1.xlsx",
  "note": "pandas-dev/pandas 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "XLS 工作簿 (pandas)",
  "url": "https://raw.githubusercontent.com/pandas-dev/pandas/main/pandas/tests/io/data/excel/test2.xls",
  "format": "XLS",
  "size": "5.6 KB",
  "license": "BSD-3-Clause",
  "citation": "pandas tests/io/data",
  "filename": "pandas_test2.xls",
  "note": "pandas-dev/pandas 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "Parquet 列存 (pandas)",
  "url": "https://raw.githubusercontent.com/pandas-dev/pandas/main/pandas/tests/io/data/parquet/simple.parquet",
  "format": "Parquet",
  "size": "2.2 KB",
  "license": "BSD-3-Clause",
  "citation": "pandas tests/io/data",
  "filename": "pandas_simple.parquet",
  "note": "pandas-dev/pandas 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "netCDF (xarray bears)",
  "url": "https://raw.githubusercontent.com/pydata/xarray/main/xarray/tests/data/bears.nc",
  "format": "netCDF",
  "size": "1.2 KB",
  "license": "Apache-2.0",
  "citation": "xarray tests/data",
  "filename": "xarray_bears.nc",
  "note": "pydata/xarray 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "NIfTI-1 (nibabel)",
  "url": "https://raw.githubusercontent.com/nipy/nibabel/master/nibabel/tests/data/standard.nii.gz",
  "format": "NIfTI",
  "size": "143 B",
  "license": "MIT",
  "citation": "nibabel tests/data",
  "filename": "nibabel_standard.nii.gz",
  "note": "nipy/nibabel 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "MGH/MGZ (nibabel)",
  "url": "https://raw.githubusercontent.com/nipy/nibabel/master/nibabel/tests/data/test.mgz",
  "format": "MGZ",
  "size": "680 B",
  "license": "MIT",
  "citation": "nibabel tests/data",
  "filename": "nibabel_test.mgz",
  "note": "nipy/nibabel 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "GIFTI 表面 (nibabel)",
  "url": "https://raw.githubusercontent.com/nipy/nibabel/master/nibabel/gifti/tests/data/external.gii",
  "format": "GIFTI",
  "size": "1.5 KB",
  "license": "MIT",
  "citation": "nibabel gifti tests/data",
  "filename": "nibabel_external.gii",
  "note": "nipy/nibabel 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "EDF EEG (mne)",
  "url": "https://raw.githubusercontent.com/mne-tools/mne-testing-data/master/EDF/SC4001EC-Hypnogram.edf",
  "format": "EDF",
  "size": "4.6 KB",
  "license": "BSD-3-Clause",
  "citation": "mne-testing-data",
  "filename": "mne_SC4001EC-Hypnogram.edf",
  "note": "mne-tools/mne-testing-data 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "BDF EEG (mne)",
  "url": "https://raw.githubusercontent.com/mne-tools/mne-testing-data/master/BDF/test_bdf_stim_channel.bdf",
  "format": "BDF",
  "size": "61 KB",
  "license": "BSD-3-Clause",
  "citation": "mne-testing-data",
  "filename": "mne_test_bdf_stim_channel.bdf",
  "note": "mne-tools/mne-testing-data 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "CNT EEG (mne antio)",
  "url": "https://raw.githubusercontent.com/mne-tools/mne-testing-data/master/antio/user_annotations/test-user-annotation-legacy.cnt",
  "format": "CNT",
  "size": "170 KB",
  "license": "BSD-3-Clause",
  "citation": "mne-testing-data",
  "filename": "mne_test-user-annotation-legacy.cnt",
  "note": "mne-tools/mne-testing-data 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "BrainVision 头文件 (mne)",
  "url": "https://raw.githubusercontent.com/mne-tools/mne-testing-data/master/antio/CA_208_refs/test-ref.vhdr",
  "format": "VHDR",
  "size": "1.4 KB",
  "license": "BSD-3-Clause",
  "citation": "mne-testing-data",
  "filename": "mne_test-ref.vhdr",
  "note": "mne-tools/mne-testing-data 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "TSV 通道表 (mne MOTION)",
  "url": "https://raw.githubusercontent.com/mne-tools/mne-testing-data/master/MOTION/sub-S1/motion/sub-S1_tracksys-qualisys_channels.tsv",
  "format": "TSV",
  "size": "360 B",
  "license": "BSD-3-Clause",
  "citation": "mne-testing-data",
  "filename": "mne_channels.tsv",
  "note": "mne-tools/mne-testing-data 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "GenBank (biopython)",
  "url": "https://raw.githubusercontent.com/biopython/biopython/master/Tests/GenBank/example_NA.gb",
  "format": "GenBank",
  "size": "567 B",
  "license": "BSD-3-Clause",
  "citation": "biopython Tests",
  "filename": "bp_example_NA.gb",
  "note": "biopython/biopython 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "EMBL (biopython)",
  "url": "https://raw.githubusercontent.com/biopython/biopython/master/Tests/EMBL/xx_after_co.embl",
  "format": "EMBL",
  "size": "448 B",
  "license": "BSD-3-Clause",
  "citation": "biopython Tests",
  "filename": "bp_xx_after_co.embl",
  "note": "biopython/biopython 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "PHYLIP (biopython)",
  "url": "https://raw.githubusercontent.com/biopython/biopython/master/Tests/Phylip/hennigian.phy",
  "format": "PHYLIP",
  "size": "521 B",
  "license": "BSD-3-Clause",
  "citation": "biopython Tests",
  "filename": "bp_hennigian.phy",
  "note": "biopython/biopython 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "NEXUS (biopython)",
  "url": "https://raw.githubusercontent.com/biopython/biopython/master/Tests/Nexus/test_Nexus_input.nex",
  "format": "NEXUS",
  "size": "3.6 KB",
  "license": "BSD-3-Clause",
  "citation": "biopython Tests",
  "filename": "bp_test_Nexus_input.nex",
  "note": "biopython/biopython 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "CLUSTAL 比对 (biopython)",
  "url": "https://raw.githubusercontent.com/biopython/biopython/master/Tests/Clustalw/opuntia.aln",
  "format": "Clustal",
  "size": "2.5 KB",
  "license": "BSD-3-Clause",
  "citation": "biopython Tests",
  "filename": "bp_opuntia.aln",
  "note": "biopython/biopython 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "GFF (biopython)",
  "url": "https://raw.githubusercontent.com/biopython/biopython/master/Tests/SwissProt/multi_ex.gff",
  "format": "GFF",
  "size": "8.4 KB",
  "license": "BSD-3-Clause",
  "citation": "biopython Tests",
  "filename": "bp_multi_ex.gff",
  "note": "biopython/biopython 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "Newick 树 (biopython)",
  "url": "https://raw.githubusercontent.com/biopython/biopython/master/Tests/TreeConstruction/trees.tre",
  "format": "Newick",
  "size": "120 B",
  "license": "BSD-3-Clause",
  "citation": "biopython Tests",
  "filename": "bp_trees.nwk",
  "note": "biopython/biopython 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "BAM 比对 (hts-specs)",
  "url": "https://raw.githubusercontent.com/samtools/hts-specs/master/test/bam/passed/level-9.bam",
  "format": "BAM",
  "size": "871 KB",
  "license": "MIT",
  "citation": "samtools/hts-specs test",
  "filename": "hts_level-9.bam",
  "note": "samtools/hts-specs 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "SAM 比对 (pysam)",
  "url": "https://raw.githubusercontent.com/pysam-developers/pysam/master/tests/pysam_data/ex5.sam",
  "format": "SAM",
  "size": "277 B",
  "license": "MIT",
  "citation": "pysam tests",
  "filename": "pysam_ex5.sam",
  "note": "pysam-developers/pysam 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "VCF 变异 (hts-specs)",
  "url": "https://raw.githubusercontent.com/samtools/hts-specs/master/test/vcf/4.2/passed/passed_body_samples.vcf",
  "format": "VCF",
  "size": "870 B",
  "license": "MIT",
  "citation": "samtools/hts-specs test",
  "filename": "hts_passed_body_samples.vcf",
  "note": "samtools/hts-specs 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "VCF.gz + 索引 (pysam)",
  "url": "https://raw.githubusercontent.com/pysam-developers/pysam/master/tests/tabix_data/example.vcf.gz",
  "format": "VCF.gz",
  "size": "328 B",
  "license": "MIT",
  "citation": "pysam tabix_data",
  "filename": "pysam_example.vcf.gz",
  "note": "pysam-developers/pysam 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "CRAM 压缩比对 (hts-specs)",
  "url": "https://raw.githubusercontent.com/samtools/hts-specs/master/test/cram/3.0/passed/1002_qual.cram",
  "format": "CRAM",
  "size": "540 B",
  "license": "MIT",
  "citation": "samtools/hts-specs test",
  "filename": "hts_1002_qual.cram",
  "note": "samtools/hts-specs 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "GTF 注释 (pysam)",
  "url": "https://raw.githubusercontent.com/pysam-developers/pysam/master/tests/pysam_data/test.gtf",
  "format": "GTF",
  "size": "1.8 KB",
  "license": "MIT",
  "citation": "pysam tests",
  "filename": "pysam_test.gtf",
  "note": "pysam-developers/pysam 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "BED 区间 (pysam)",
  "url": "https://raw.githubusercontent.com/pysam-developers/pysam/master/tests/pysam_data/ex1.bed",
  "format": "BED",
  "size": "26 B",
  "license": "MIT",
  "citation": "pysam tests",
  "filename": "pysam_ex1.bed",
  "note": "pysam-developers/pysam 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "FASTQ 测序读段 (pysam)",
  "url": "https://raw.githubusercontent.com/pysam-developers/pysam/master/tests/pysam_data/faidx_ex1.fq",
  "format": "FASTQ",
  "size": "320 KB",
  "license": "MIT",
  "citation": "pysam tests",
  "filename": "pysam_faidx_ex1.fq",
  "note": "pysam-developers/pysam 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "FASTA 核酸 (pysam)",
  "url": "https://raw.githubusercontent.com/pysam-developers/pysam/master/tests/pysam_data/ex1.fa",
  "format": "FASTA",
  "size": "3.2 KB",
  "license": "MIT",
  "citation": "pysam tests",
  "filename": "pysam_ex1.fa",
  "note": "pysam-developers/pysam 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "SDF 小分子 (MDAnalysis)",
  "url": "https://raw.githubusercontent.com/MDAnalysis/mdanalysis/master/testsuite/MDAnalysisTests/data/molecule.sdf",
  "format": "SDF",
  "size": "4.8 KB",
  "license": "GPL-2.0-or-later",
  "citation": "MDAnalysis tests",
  "filename": "mda_molecule.sdf",
  "note": "MDAnalysis/mdanalysis 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "MOL2 小分子 (MDAnalysis)",
  "url": "https://raw.githubusercontent.com/MDAnalysis/mdanalysis/master/testsuite/MDAnalysisTests/data/mol2/Molecule.mol2",
  "format": "MOL2",
  "size": "4.4 KB",
  "license": "GPL-2.0-or-later",
  "citation": "MDAnalysis tests",
  "filename": "mda_Molecule.mol2",
  "note": "MDAnalysis/mdanalysis 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "PSF 拓扑 (MDAnalysis)",
  "url": "https://raw.githubusercontent.com/MDAnalysis/mdanalysis/master/testsuite/MDAnalysisTests/data/watdyn.psf",
  "format": "PSF",
  "size": "2.0 KB",
  "license": "GPL-2.0-or-later",
  "citation": "MDAnalysis tests",
  "filename": "mda_watdyn.psf",
  "note": "MDAnalysis/mdanalysis 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "TRR 轨迹 (MDAnalysis)",
  "url": "https://raw.githubusercontent.com/MDAnalysis/mdanalysis/master/testsuite/MDAnalysisTests/data/surface.trr",
  "format": "TRR",
  "size": "1.3 KB",
  "license": "GPL-2.0-or-later",
  "citation": "MDAnalysis tests",
  "filename": "mda_surface.trr",
  "note": "MDAnalysis/mdanalysis 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "XTC 轨迹 (MDAnalysis)",
  "url": "https://raw.githubusercontent.com/MDAnalysis/mdanalysis/master/testsuite/MDAnalysisTests/data/coordinates/test.xtc",
  "format": "XTC",
  "size": "580 B",
  "license": "GPL-2.0-or-later",
  "citation": "MDAnalysis tests",
  "filename": "mda_test.xtc",
  "note": "MDAnalysis/mdanalysis 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "DCD 轨迹 (MDAnalysis)",
  "url": "https://raw.githubusercontent.com/MDAnalysis/mdanalysis/master/testsuite/MDAnalysisTests/data/coordinates/test.dcd",
  "format": "DCD",
  "size": "1.1 KB",
  "license": "GPL-2.0-or-later",
  "citation": "MDAnalysis tests",
  "filename": "mda_test.dcd",
  "note": "MDAnalysis/mdanalysis 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "XYZ 坐标 (MDAnalysis)",
  "url": "https://raw.githubusercontent.com/MDAnalysis/mdanalysis/master/testsuite/MDAnalysisTests/data/coordinates/test.xyz",
  "format": "XYZ",
  "size": "1.1 KB",
  "license": "GPL-2.0-or-later",
  "citation": "MDAnalysis tests",
  "filename": "mda_test.xyz",
  "note": "MDAnalysis/mdanalysis 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 },
 {
  "name": "PDBQT 对接输入 (MDAnalysis)",
  "url": "https://raw.githubusercontent.com/MDAnalysis/mdanalysis/master/testsuite/MDAnalysisTests/data/pdbqt_inputpdbqt.pdbqt",
  "format": "PDBQT",
  "size": "144 KB",
  "license": "GPL-2.0-or-later",
  "citation": "MDAnalysis tests",
  "filename": "mda_pdbqt_inputpdbqt.pdbqt",
  "note": "MDAnalysis/mdanalysis 仓库测试数据原文件，原样下载（未转换、未裁剪）。"
 }
]


def _log(message):
    LOG.parent.mkdir(exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with LOG.open("a", encoding="utf-8") as handle:
        handle.write(f"{stamp} {message}\n")


def _is_html(head):
    low = head[:2048].lower()
    return b"<html" in low or b"<!doctype html" in low


def _fetch(url, target, range_bytes=None):
    request = urllib.request.Request(url)
    if range_bytes:
        request.add_header("Range", f"bytes=0-{range_bytes - 1}")
    with urllib.request.urlopen(request, timeout=300) as response, open(target, "wb") as handle:
        head = b""
        total = 0
        while chunk := response.read(1 << 20):
            handle.write(chunk)
            total += len(chunk)
            head = (head + chunk)[:2048]
            if range_bytes and total >= range_bytes:
                break
    if range_bytes and total > range_bytes:
        data = target.read_bytes()[:range_bytes]
        cut = data.rfind(b"\n")
        target.write_bytes(data[: cut + 1] if cut > 0 else data)
    return head


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    INPUT.mkdir(exist_ok=True)
    if not args.dry_run:
        LOG.parent.mkdir(exist_ok=True)
        _log(f"--- {pathlib.Path(__file__).parent.name} start ({len(DATASETS)} items)")
    failed = 0
    for item in DATASETS:
        if item.get("not_applicable"):
            print(f"[{item['format']:10s}] {item['size']:10s} {item['name']}  <- no download (not applicable)")
            if not args.dry_run:
                _log(f"NA   not-applicable  {item['name']}")
            continue
        url = item["url"]
        name = item.get("filename") or url.rstrip("/").split("/")[-1].split("?")[0]
        target = INPUT / name
        print(f"[{item['format']:10s}] {item['size']:10s} {item['name']}  <- {url}")
        if args.dry_run:
            continue
        if target.exists() and not args.force:
            size = target.stat().st_size
            print("   exists:", target.name, size)
            _log(f"OK   exists      {size:>10}  {target.name}")
            continue
        try:
            head = _fetch(url, target, item.get("range_bytes"))
            size = target.stat().st_size
            if size == 0:
                raise ValueError("empty file")
            if _is_html(head):
                raise ValueError("server returned an HTML page, not the data file")
            digest = hashlib.sha256(target.read_bytes()).hexdigest()[:16]
            print("   saved:", target.name, size)
            _log(f"OK   saved       {size:>10}  sha256:{digest}  {target.name}  <- {url}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            if target.exists() and target.stat().st_size == 0:
                target.unlink()
            print("   FAILED:", type(exc).__name__, exc)
            _log(f"FAIL {type(exc).__name__}: {exc}  <- {url}")
    if not args.dry_run:
        _log(f"--- done: {len(DATASETS) - failed}/{len(DATASETS)} ok, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
