"""Fixed execution of approved frozen operators (docs/protocol/capsule-run.md)."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import tempfile
from functools import partial
from pathlib import Path

from . import timing
from .. import nodes
from ..assets import blob_store
from ..graphs.bindings import (OperatorKey, _identity, inspect_form_graph, normalize, validate_declaration,
                               validate_structure, writer_outputs)


# SHA-256 of canonical metadata and exact UTF-8 source, respectively. Process
# isolation is not a sandbox: never run arbitrary code, even from a valid plan.
_APPROVED = {
    ("operon-bivariate", "1.0.0", "bivariate.kendall"): (
        "bee0b14cdec6d56baa0734297f361aae35505d4f5a1e36d291b28601d3b26890",
        "c237db60351cc399903436b207d2ed459a8b2bf519755364b657cd089b47816b",
    ),
    ("operon-bivariate", "1.0.0", "bivariate.ols"): (
        "9782b966d2ed7756247d575a77c811af6eb7f9e946d1d762d4ef4d40d0f8c18b",
        "fcb29702d3bc4608adb6dd219348c88958c10eb3be281f637eec7f9627db4a5f",
    ),
    ("operon-bivariate", "1.0.0", "bivariate.pearson_r"): (
        "495de840f3d599c3e56f21faeceed9788fee8922c4c727ec9d3e5ff68806b36c",
        "253f6b0c113991cd830f8a5c714a3f54ea2967cdc5e3569018d88f0541d0d805",
    ),
    ("operon-bivariate", "1.0.0", "bivariate.siegel"): (
        "bb308a2947b430d0a145b6fa087f6c8108f6228d6dc04fcc2b0b2632c44b7aba",
        "ba0067abde9d8b483342715fa61fa2aa546c26d2948b85dd0dc8cb7d13174e16",
    ),
    ("operon-bivariate", "1.0.0", "bivariate.spearman_rho"): (
        "e8a69dd161ca174a47e64e1b30d4a62ba91f77f528a1e3a0c752f6331b547678",
        "7f839f81c605a2ce35e38ede194638677c87a9de8eab95cce31e11b0249c06a1",
    ),
    ("operon-bivariate", "1.0.0", "bivariate.theil_sen"): (
        "22a1b098fb3d4ccb5957e980dddd7586e895d5dc5ead2e498e00ce63e09e6884",
        "fc387744b9741607d5c49d315fac3e8d95dd5721a8cc068d1fb8bbc07eca875b",
    ),
    ("operon-association", "1.0.1", "association.cramer_v"): (
        "ed16b87b21727a111eea5f1f0931a3b92230abb855f0ec23b9cec064cb17959d",
        "9724e95bd755bceb9b6735715856214a184880a9f05168024472666c28d2a76d",
    ),
    ("operon-association", "1.0.1", "association.kendall_tau_b"): (
        "841fc9881107d1e6a0837078ef54aa54320e46fa1c08661cc91ff6452a8cda2f",
        "5678461ba497953e0a186d680aed0feafcd9a490e656eb9887376d13494fc5d9",
    ),
    ("operon-association", "1.0.1", "association.pearson_contingency"): (
        "75cb3721fa8cdaaf26304d99b161039e9bf574809d156bb4ee2a8d2f9fd04d28",
        "0b3c20c5db8ebb87522122ae46ad3ce61a8e39c6cce151c42280e7134330bee5",
    ),
    ("operon-association", "1.0.1", "association.somers_d"): (
        "e990ee29d5d83a69c0e1713ec749fe74d6a44ad6410ba595f4a7260aba14ef24",
        "5a9b8fea7f6c55903c649bbdf5f97845dbceef1751582665432195b4d367700a",
    ),
    ("operon-association", "1.0.1", "association.tschuprow_t"): (
        "463ba0a8971a95973b92574f523040194354ec6df0fa19a80a39757e8f58b43c",
        "8157032a90797a55ecc641f913923abace11939a8e8dadcc4f8502165b6236ed",
    ),
    ("operon-classification", "1.0.2", "classification.classification_metrics"): (
        "8ca9eb365c530711cc8fc426e2d9f65b355435e5a23f9dbca7a43f7ff8cd0c01",
        "9b3804c51b92e2453625e84a81f68d9a3f79abb16309b5e229d1c94f54cfa331",
    ),
    ("operon-classification", "1.0.2", "classification.decision_curve"): (
        "cf2d05290e01691ed071c907401cf4d84cec9f9e1d3f6e5874757e046c011862",
        "a983b46b32ecf0a87f040d98957b87b88b80920f4af4fc25c4ea7839f7283c42",
    ),
    ("operon-classification", "1.0.2", "classification.delong_auc"): (
        "b9c2115bfc99ec26d25ad726195d8411a2c0b25f043fc5b59b0960e6ae3d988a",
        "f5b5ddf0360dd231c78aa03e0a3b5d34dc8e8324bbf54c9520006031e28cd843",
    ),
    ("operon-classification", "1.0.2", "classification.precision_recall_curve"): (
        "09bf73496ba148608c1d86505af3e5c4bb3bdc12caaca83e45c1490c38205861",
        "c3ed9afba791596a5da07c749a9a94b85779eda38fcbe127484946c141ca224f",
    ),
    ("operon-classification", "1.0.2", "classification.roc_comparison"): (
        "33c26911f96d8619fc5b98d287d9582035fbf08c900fc28a42ccd202c8e99cdc",
        "fcbd4fef04d5a04c86135c24f025cd187062900589f40f3729df5698831f18f3",
    ),
    ("operon-classification", "1.0.2", "classification.roc_curve"): (
        "6270c639a3242b49771d1352d73f2da3588f35b71a846718f32156b285efcc68",
        "e807d8520ceec1568820740b9b6e11556c471abae294727860ab482bf4d98b11",
    ),
    ("operon-classification", "1.0.2", "classification.youden_index"): (
        "2d4b74179c35e89688326017d008711ceaff420d152c860fb63c50445bc23978",
        "17c8281bae232fae787112073b774b08eeb8299e53be7d7c3d0ae0769bec5a4f",
    ),
    ("operon-influence", "1.0.1", "influence.cooks_distance"): (
        "0fea84a73b84b4ba584059680181ebe6b9ecc875d1663ed2a69a04dfaff667d3",
        "984b19c3dc9525bd9f6bf247e687257a1680d295a3399d72717b16d963fd21aa",
    ),
    ("operon-influence", "1.0.1", "influence.covratio"): (
        "dd136ffa3ab45b8dee77a37bf28c53541644e123642c84cb5112b37c19a3d130",
        "0ee05f20e39de045e89ac7bf237970e7bf1494186de97ab92d5eb1c904ec1b27",
    ),
    ("operon-influence", "1.0.1", "influence.dfbetas"): (
        "4179dce763bc39b6a3903a09f3552b4f12e9ea3a00edd4a6f189a758c2af8749",
        "de46b4f6b96e0f5dbbc7b5d4946290f90f0e6500b728685d1f09be5b88f3c716",
    ),
    ("operon-influence", "1.0.1", "influence.dffits"): (
        "a77f07b2b7794da89bde6e64eda2167e0e0ea8db6e25f7533849f025b1706da7",
        "cf077905064a1c732b364173c1f089d8fde41e13896299283a15f95d1b81cef9",
    ),
    ("operon-influence", "1.0.1", "influence.leverage"): (
        "837be55c69d9f4d287351118212a417c93753b15befd27c524fde6ae6bf60eb7",
        "258e477dc0ba32e60383c85856f304dc775b270e4ba61af06e687f3231015554",
    ),
    ("operon-influence", "1.0.1", "influence.press"): (
        "9a54d8cac097dc595c0ad0429060e2c0d4243c829a057bd9d1bcb30a7823f9cb",
        "933f95711c7157766b5fa41c29ef3a45fec6193885d82837f2f00d39bb3b6d7a",
    ),
    ("operon-influence", "1.0.1", "influence.standardized_residuals"): (
        "5523f0f75e0adab928fba45d62f001e7ff21fda6d828171cf2be2a48efe4a1b8",
        "5741367af927956b7c11f15623614df25295e63680b7bd5e25831d98f01588d8",
    ),
    ("operon-influence", "1.0.1", "influence.studentized_residuals"): (
        "6d24462df6e132afe36c363981e9368073e8cd535433d95976419d5895666754",
        "f001db5758fc9ec76545a8ad1dcbdeb5b68b210a927d8cca6e843097f75ddd36",
    ),
    ("operon-matrix", "1.3.1", "matrix.cpm"): (
        "1056c85531a39390391a559d1695a21ecad163a5dbfe252463128bf65804f36b",
        "b89a7ebe25137266268f86375938620f83d1cd1b771c8b7281922fe6eac04b6e",
    ),
    ("operon-matrix", "1.3.1", "matrix.read_mtx"): (
        "f0d4ee31bc7ff4e7cbf52c20e579fdb9aabd18134ea4ada206431728a2796462",
        "0ea7486e6fb96e840338da8359304a2355ced52ce7c8089ee77007d93e99a874",
    ),
    ("operon-matrix", "1.3.1", "matrix.score_difference"): (
        "33a4a3d316a05584d48495ebac368659930fa636b8f723d03775aae8ff1b7b76",
        "e01b309f9b6d83d214ff7af8696b758b4d182cf4bb5c517ca6514e4cf976c659",
    ),
    ("operon-matrix", "1.3.1", "matrix.select"): (
        "0768c8e53a7c1ac6599c214df4d0aae9583e1b3f3cb8051b035266dab51ae6a9",
        "e685fda5f26396810fa338f4d3ae1987fd4213410197ae6e9fb6673de92eaf01",
    ),
    ("operon-matrix", "1.3.1", "matrix.to_mtx"): (
        "32695018cd2911bc1b181adda642a9f3e0ab5c992792e3eb515e3baac2c2f6dd",
        "06fd99be23d808082aca5b0865bd602babdd9bb0782c55e026a2382c860f340b",
    ),
    ("operon-partition", "1.1.1", "partition.adjusted_rand_index"): (
        "1ab0a8328dfbe2e991a19fec43d3e694b94531211a878347177c9b60cfc03b38",
        "82ec61c68ef23d67787a6eb2dd77ee1d42438c43d52ca3eaaee08913e47ff69c",
    ),
    ("operon-partition", "1.1.1", "partition.fowlkes_mallows"): (
        "105cfeaaa5ac4c2d0e9237152a90a38747d5c194902f925a4334f576c52c80e7",
        "7af47a131689deb71f49eed95e77d262cdbedd79477e5d9afed810792ec5ea1f",
    ),
    ("operon-partition", "1.1.1", "partition.homogeneity_completeness_v_measure"): (
        "02866a19dfe05a5bb28ca71c0acbee83e1ab979af1cb56bc9e38061e1044ac00",
        "90b0015df3e658640bafd3dfe7c9b9907bbd1ae8f8b5ea1e25e6840e9da61d60",
    ),
    ("operon-partition", "1.1.1", "partition.mutual_info_score"): (
        "97219ebc49ea9cb24516b5b5948f1cd5dbfcc6d8824cfd93f462471ee3a21127",
        "c38e17148fa23bee188a34cd676352826cb083923a48cf21958d358b052defc8",
    ),
    ("operon-partition", "1.1.1", "partition.normalized_mutual_info"): (
        "7715af020d97b76ceb426965d14564b30271a4dedef57fdd5487266f0aca7867",
        "56c19e413cfe660aac82eb55610e5c595f4a369db8555a7b014ee4d81bb6df43",
    ),
    ("operon-partition", "1.1.1", "partition.pair_confusion_matrix"): (
        "5bf6a9b22d11a1d5d9d445e502edaf2860f20b8fd5241e118cdcbb5ac048f105",
        "c1f4667ce3d16b30f8ac09aba53d530d3fac36008cde957af636d549035a2845",
    ),
    ("operon-partition", "1.1.1", "partition.rand_index"): (
        "dbb0c01e02636c93799100070b66277e17073f3deaf41ba60cea7bb5deefa988",
        "7d20742f0aeb36c8216b573efc602eaa9de2a74adc55fe93baca1a3b9cc847f5",
    ),
    ("operon-partition", "1.1.1", "partition.variation_of_information"): (
        "70060550fd71ca74a41ddeb1e507d101d1d57d473907e171821c640b090519d6",
        "b2753177b57a3fe41e77b95d5dfed65d5ec9beadf8025906f778be203813fc42",
    ),
    ("operon-seed", "2.7.1", "operon-seed.describe"): (
        "df58ab16276f9d254a51323f1517ad56bba780be55172f08dca9bebfd9bfdea3",
        "eb237bada4f97b2f5d55820a49a127e7669ddb4e8db810a6837042bb7e60cff5",
    ),
    ("operon-seed", "2.7.1", "operon-seed.impute"): (
        "5fb81f59e2c6d23430363906bcd4c89a3847c1beb22feb76bf08695ae4560a34",
        "aedf24a95311b9fb5670039037e099b030a8960515d9404a82804d61eb83fe05",
    ),
    ("operon-seed", "2.7.1", "operon-seed.log_transform"): (
        "f7d81a6d261bf0cfaac6e319f0b9bc6aa6708ab1ff941856ba59e4c09a6694ef",
        "2aa32e8d2c0003e9cfa02d5f0ccadd3582e255481590dc70a5fb9cd1e4745921",
    ),
    ("operon-seed", "2.7.1", "operon-seed.min_max_scale"): (
        "0e2d78fb181b7237f253ef3fcd7255748ba5284b4f7bb5218bb0bff6f11c178d",
        "9e87169922c06d6423ceb7aea3fb127cd97e2374b7ed1956b2fb4629957726c4",
    ),
    ("operon-seed", "2.7.1", "operon-seed.missing"): (
        "31334aba20e9fba7bfafaeb49c9aee01134321117ea77361beca7aca5b557bf5",
        "71e5e990a1c4d882d1ba65550c98bf34e6164cd8f321ddbd19a41690699c996a",
    ),
    ("operon-seed", "2.7.1", "operon-seed.rank_transform"): (
        "63869ca2a79d5827262b1063283bf35de8d63fad684801eba3bcc276497e7894",
        "eecc5a4b1a86be428b537b6087409bede6cab98476504457a8bdcd922d0ebf3f",
    ),
    ("operon-seed", "2.7.1", "operon-seed.read_table"): (
        "ffe82eb5aa70249db9e0cc92ca7ddc8618c971027c24dc29e8add4e3db868437",
        "8fa7f3103855179cd266c799dcdb33932bbe452d032f3a45271393a42a2a4660",
    ),
    ("operon-seed", "2.7.1", "operon-seed.robust_scale"): (
        "1c514f0f00ba1a82b4b1cc8d08c7a5c6e6e136bfe719dcb98a07bcfa9d5dde4b",
        "feea35dc5bfbf51f7038156b6f3ea34ded65b6eb5825ae48c351091173856a5a",
    ),
    ("operon-seed", "2.7.1", "operon-seed.scale_features"): (
        "6d03013e56227c612fc7b0d24b76c6c4aea7ef5c8cdbe7ea1b28c149225c0315",
        "5ae45c28378b288a3b7ea055d78764b207bf7a8009ff0f49b7064b3cd350734f",
    ),
    ("operon-seed", "2.7.1", "operon-seed.softmax"): (
        "3e3df01eac5e1709745868f5a5034e2d6d5aa68af95f358763cc17586cb35db8",
        "4a40ac28c728bc1c370320c2921e2b01be1b7b149ec64e32b94efc4898b59c73",
    ),
    ("operon-seed", "2.7.1", "operon-seed.to_csv"): (
        "69caeab15221236530d50a918211115a9d64ef0caa329780c45cd985b61fb8e2",
        "509de3c5c42d9fe35c11eb16772086f5a314439425a9b6d6e6004796f4987e82",
    ),
    ("operon-seed", "2.7.1", "operon-seed.transpose"): (
        "1c2a05f2a24c61b39cde1760966e37a5b8c09d76cb482feb952ee458dc5b1e22",
        "de1923151c85125cb24e234c4ee564d47a7c5218872b806f887daddd40fcc9ba",
    ),
    ("operon-seed", "2.7.1", "operon-seed.winsorize"): (
        "509b2967576d72b4f5663c3929c71513f8d6279ccf06f15270c2c1c123d52b31",
        "d47556644cf32e77cc1ff789b2007f90dca1ef01a4f190184da8bf93f6d61bce",
    ),
    ("operon-seed", "2.7.1", "operon-seed.zscore"): (
        "48fa5cab33d221b88363d238cefcee61de2dfda81dcdd11ef379a41e18f1a632",
        "a65e43ea957cd91076d4a46664b551a0c7fc154c9a97dc7e6990a87361fe7684",
    ),
    ("operon-spatial", "1.4.1", "spatial.agreement"): (
        "6dd596680f96abeb736da264a13f666e7cb64646217387b8e1bcb518b86ffd6d",
        "13b0311435b5d2cb97a28a9fa4429384095d6fce4e71bec1937363eab00309c5",
    ),
    ("operon-spatial", "1.4.1", "spatial.neighbors"): (
        "4cb390c99f6175e31611c06a1e60ee311be242cc5adde786bd924750f3f0c893",
        "b9a1361866f71032fc86467aa8bee60e1efa3d393b101e420a6907018da11b88",
    ),
    ("operon-spatial", "1.4.1", "spatial.normalize"): (
        "bb78bd85fd28c74c2690ca8f76fad50099814ef23bbb724d002c337851c1b563",
        "61f1b8f8d35dcabb3c419ea7515450a3b76b09c9c43e7064a5465286e00649e2",
    ),
    ("operon-spatial", "1.4.1", "spatial.partition"): (
        "6305ff5daf9cad619199e1e169bd835fbcdac1242745723545a5756e8ef41397",
        "cabd6a0c3b2b0ab57cefc20f92e25a13d9aa437f23e45609e1bc211a89500c7a",
    ),
    ("operon-spatial", "1.4.1", "spatial.read_reference"): (
        "fc30cad3a3c073c1a3e3891b40007907905ea0243ca5c708973920c66e6cbe97",
        "0800ec83586424d4464cbe769999477e3011f18b5054eae571490c5383f09ba7",
    ),
    ("operon-spatial", "1.4.1", "spatial.smooth"): (
        "fdbf0bbfcc68dbb64013d0c6cf54819f205472ecc3ab01e0778f3ed552c25d1b",
        "50cdf9ce2bb45cfa6a8b0766d5e93e88e2022054dc671c7caec502f456621688",
    ),
    ("operon-statistics", "1.5.1", "statistics.agostino_test"): (
        "62362192fa9c7601b32aba86f29806c695126f47449ad3c75dd3f07cc893ebac",
        "5847ca640191462674aa3f48279578c6f9b8b95f5d9c5beaaafba1baa4321ac1",
    ),
    ("operon-statistics", "1.5.1", "statistics.anova"): (
        "7ad3719de7ac737b01bcbcc2d28a805fd0147477f2ed9eb1056586202738356d",
        "60b1e86c18eb2e4a331bcb132d2fc4c89c4385117b903e7fac3fd08ae6a23612",
    ),
    ("operon-statistics", "1.5.1", "statistics.anscombe_test"): (
        "2e662b1ebe4cd994962963904576b4c6fe87defad761e81162517e4f46974333",
        "cc5ac18b393f59fa7664e001c3f05bbd84b70fa0863e4d4619d02f746d12efe6",
    ),
    ("operon-statistics", "1.5.1", "statistics.bartlett"): (
        "d07a770d41c25a5bf0581de2b0c74d9f1e47d1861adb637c81082270809e54d4",
        "19d3750c19f722f6e665678e01bd1fdc44690c7135e427f28caa5817de119f2b",
    ),
    ("operon-statistics", "1.5.1", "statistics.bh_adjust"): (
        "36edff26819f8dfd193381c4d1ab34c99b65c8ae62e17ddf6e8d76f30c42820b",
        "d7e89dfa5affb82f0ec30de76e55535420ea7229d6ae48528e0f25de06e98428",
    ),
    ("operon-statistics", "1.5.1", "statistics.bonferroni"): (
        "5f5fb0e6835601414d09c8afaaa2e510c87f70d2057f5f15989ce6a1a3cf3137",
        "72e2420ea5ed54b5e2777e06e8a6338073f119b7daf4d7d34c4a119281dcfe5d",
    ),
    ("operon-statistics", "1.5.1", "statistics.by_adjust"): (
        "851f0fbbeebe8ab16fc2cdadd85d88d0b2c1b4a1f5401ccdb68bd92745137dfa",
        "1de3ec0b9930d136e585e56ed7d2761cb83ecf0dc8a6696759a9208dc1a20001",
    ),
    ("operon-statistics", "1.5.1", "statistics.chi_square"): (
        "f1c97715b13dc2c393b4272957b04e4f59205d425584a98b454aedda713179a7",
        "c6c56d24ea7e9748593a5946ad628d5623f0b61300d88b0ce62e384b14a69676",
    ),
    ("operon-statistics", "1.5.1", "statistics.fisher_exact"): (
        "5323a507ba4919e711445b0771bed72b0e294159ed7aa36a57a9552bc6005be4",
        "349d555c614ed437674e8cf804e6ae93cd90245180fd4d7d90df722b146b349b",
    ),
    ("operon-statistics", "1.5.1", "statistics.friedman"): (
        "b6ea893ef98b4dd5350c9c977d70994bb7a7ad610e5412a630c62bc9a1aaa242",
        "d99b40d2d5d088be3c1fc4c9892c9f81b4a822d68f091be7e18df911b27b5315",
    ),
    ("operon-statistics", "1.5.1", "statistics.g_test"): (
        "e27dc46189680079397089e88549cc18c33b6804efe91fce4be01954e8cb5cb8",
        "6414e4e842a19baa5fb90dc39ffbd5fa6c76c3cbe4a0d96e91ecf5afec576390",
    ),
    ("operon-statistics", "1.5.1", "statistics.holm_adjust"): (
        "fac56395fe76209782e8d9aca6373dbbb66d2af4b1469819e800e90bb2a97fdd",
        "104ff26b3d2dce0b5d7ddf9daa676db235c7deaad6fe866932dbf9239fb63d29",
    ),
    ("operon-statistics", "1.5.1", "statistics.jarque_bera"): (
        "82fa28f730811867566e76ed80d23624559be8df6ce4dac9e0ad1c0855370536",
        "3950f5e588ee0bbbd596b5873466185dc1977bb23317352ad3209e1c31ead90b",
    ),
    ("operon-statistics", "1.5.1", "statistics.kruskal"): (
        "6965241c12087ea3ed216ef075e6dfe92e921e2ab37b2e5650d29914b4edcc22",
        "701501378640069c2b1b2a99cbbf464bdd33a640cb0d7993c8ab4f6374a7e65d",
    ),
    ("operon-statistics", "1.5.1", "statistics.levene"): (
        "3708650be2032d44ed488244d48e276c1686837e283b7c40ee21a8c78b244386",
        "80e3772b96347660a993ce6c4357c7fed159eca9695cee9848faefb2d3d2c9c3",
    ),
    ("operon-statistics", "1.5.1", "statistics.mann_whitney"): (
        "dedf50f8b2c5f07849e27c8d72f5913534634c30d81ccb28b8bedc9ab029f70a",
        "845f93131ab4a4f8cea2b06ce48c6e606e1b1403d394c85b4467d9081930d9e7",
    ),
    ("operon-statistics", "1.5.1", "statistics.mcnemar"): (
        "24c5d141ec352de10c386658bd324b17f5f15c83ba800142c19f731253b08a9b",
        "d851ccdfbcda0c98d852b90c8d7778fa018868b7bf581f011d840fa53340ab5c",
    ),
    ("operon-statistics", "1.5.1", "statistics.normaltest"): (
        "9371ce7bb06a2ae883095810ccf8b364f3dda2e90ddc378cfc6af85fa7fb53bc",
        "053453a941e2736a312eb00c307088f89219247ec17e02697d9494f59faf12ab",
    ),
    ("operon-statistics", "1.5.1", "statistics.sign_test"): (
        "fd31614c9390e0d61f9749fcb56108f0de0d2e4e84de62cf87aaa96b0ab66dc9",
        "6925b6839d34a77b65eb8fe837c0f2e186a19430fc5831dc638354c5cf3f759c",
    ),
    ("operon-statistics", "1.5.1", "statistics.ttest_independent"): (
        "d5a5442d0a8576e24c33f8f21932b17898abc8bb84ad011b19b7186bfa321a93",
        "782d4d3b90826a4209eb05311b81daafa6cb2b5bffbb24a2b3e9c0ae58643865",
    ),
    ("operon-statistics", "1.5.1", "statistics.ttest_one_sample"): (
        "2beeab7d51196c91e4b74907681ad62cc3cc143552966553bfe06571e72f8eea",
        "b70a177cba583b35d69418750c899891ff4bfeea892f7fac60f082b46d05b70e",
    ),
    ("operon-statistics", "1.5.1", "statistics.ttest_paired"): (
        "c57a790c589539cb9ca5865b37974ee4eaffdbf77853dfc608d82ed28b7bf79e",
        "560e60a07fcfffeab8ab23ae747629a1b07569e9c3479b3d64fe796ec3cd5520",
    ),
    ("operon-statistics", "1.5.1", "statistics.var_test"): (
        "e485b40eeebb2a382681bad1a47376b6443f267b730ec96871f0ce73d0f898ba",
        "e7dd178ff28d3042016cdda7d8835a1b10b6cb3083374716437f5a89a3037fbf",
    ),
    ("operon-statistics", "1.5.1", "statistics.welch_anova"): (
        "4e464080a49aedaf954b43af2e6ce19e2c537d18acb5c952f22a0204e3a74751",
        "57bdb32ef7a07707db6992cafe78bc99afc798e3c41bafdfd1a2473ceef6e625",
    ),
    ("operon-twosample", "1.0.1", "twosample.ansari_bradley"): (
        "96e283473f038e906618f9b9c38a6e8949c8851d91e6ed5e7b1f330a0f3c7a9c",
        "a7f29d1ab843409296df583d1465dfaa68167373aa19d004e8f6dd4c8a8d1319",
    ),
    ("operon-twosample", "1.0.1", "twosample.mood_median_test"): (
        "9200cc0ae247f0441bd3dac9f1c4b67d2465150db463372656dfe28780759900",
        "a635587d769892b936259979e36aad239b82f34412e87896a40c25663201df83",
    ),
    ("operon-twosample", "1.0.1", "twosample.mood_scale"): (
        "95633661122f98e4d6544df250930dd8f6d17a8e57a882430088af46d076897f",
        "3162cffc5f853dc02154ad5a6c1c37ca2e66eb6dc90921ad55b6630a582f2476",
    ),
    ("operon-twosample", "1.0.1", "twosample.yuen_test"): (
        "a6ae280366a5c1547a9b338de9e1169cd712fd54faed4088fa6e1fffc75231ff",
        "666407a9366e403649832dde65b0d3a68119c37256c5d7d85329453f7e729a21",
    ),
    ("tables", "1.4.2", "chart.bar"): (
        "a19ca538e065327ba585c73193ef4b4bcbea2227a391b9048fee37083c21aa80",
        "de4469e7370c7c1d5cb53202da9a17ebbd1f76146c1f525ea1725f43fd08ce51",
    ),
    ("tables", "1.4.2", "report.summary"): (
        "9237a647814ab4f2e92c68cac7d385bfa576cd2d483f772c883c1313c4078bce",
        "dda8a466e2f58643e508835e3a17fba067bb9ea1a9fc63a48275c9b265896128",
    ),
    ("tables", "1.4.2", "table.group"): (
        "a24b7942bc987d103fe2aae3f069b08aa27e86ecfc28570f0829d921defd845c",
        "7cf4715d465474eba6fed4eeacfab1ab707fc95ae5f6ab68605cc19664ccc5ce",
    ),
    ("tables", "1.4.2", "table.m49_region"): (
        "ddd9cb3131af7cd4f3646c3b76515e6d66b288c671058525c51f2c812cc9abcd",
        "b0552e1c544ff4cbdbb42979e1f399ec121a289f660de922eec8de34bc838a60",
    ),
    ("tables", "1.4.1", "chart.bar"): (
        "bc20fa456104cf1ebc6febf764b16e2244f2a213f3a2ef5970db8d5488d1b3ee",
        "de4469e7370c7c1d5cb53202da9a17ebbd1f76146c1f525ea1725f43fd08ce51",
    ),
    ("tables", "1.4.1", "report.summary"): (
        "0a4918b7c3203ce31f811472e95cdcd889360c8da7ea66b611a13b0bc9cab566",
        "dda8a466e2f58643e508835e3a17fba067bb9ea1a9fc63a48275c9b265896128",
    ),
    ("tables", "1.4.1", "table.group"): (
        "35c6016c5f2f1ee742d33a1e6009ca9202bcac691ef53a93e4e9203bb23aaa6f",
        "7cf4715d465474eba6fed4eeacfab1ab707fc95ae5f6ab68605cc19664ccc5ce",
    ),
    ("tables", "1.4.1", "table.m49_region"): (
        "d1c2cc361141b16d747678208c0fb2103556b465bb0b7e0dabf07d7ea9163857",
        "b0552e1c544ff4cbdbb42979e1f399ec121a289f660de922eec8de34bc838a60",
    ),
    ("operon-forecast", "1.0.0", "forecast.binary_set"): (
        "339d07c9d8bc39f33d982e92e47495e6b30e74c39169aa054df5a684b42cf74e",
        "5ec03c041c498de499ce25b588a71a713dd3311f7e585eba3f245d3bd80abb83",
    ),
    ("operon-forecast", "1.0.0", "forecast.changepoints"): (
        "25aa9a8fcb5a283d073ccd644aeddccf0a2259f31bbd2405520286f2a8b4bea9",
        "cc08f62d97345990cf0c10be773b3c67ec5cf2bd625a1fcdf5756631294bfec8",
    ),
    ("operon-forecast", "1.0.0", "forecast.interval"): (
        "9c119f14f79453ff621f2c0c2f59bef5b3300516b48f01749a5f0ab356532f94",
        "9d78fdc4c97304f052dc6e5856347876b9dbc6ffabf48086c7bb016a4427771c",
    ),
    ("operon-forecast", "1.0.0", "forecast.local_level"): (
        "40d3ef1c798fb33f8d3a524fc2cfe4af1237a64dbbaae225ae25ee38cbce3411",
        "b6df96082bdc9dac2d8c9a5a11294d0ba370007a29008b0035c4ce052ab67a37",
    ),
    ("operon-forecast", "1.0.0", "forecast.viterbi"): (
        "8129f04e46c426d81d7497bb1e57c12891afbdd008112e31025c817ec1f0cfd5",
        "4034105bb529bb7548f70ddc3c2b3ed35b008a7d135d8a336385e12516268f9f",
    ),
    ("operon-glm", "1.0.0", "glm.gamma"): (
        "6e35e967abdf5ace6b9959e1086ea0bab49ead637548f78ffb3e870f68a10778",
        "67c81b9cce730446d0380339f41f0876762955b3c9a54c32b8a7aa4b81810099",
    ),
    ("operon-glm", "1.0.0", "glm.inverse_gaussian"): (
        "716fcb02760ca67edfb75d6da6dc623116eea0e5fee54af96cfd558a205f28b3",
        "52feff2cf5e46def0483123f630508a3dd667e9fbc31a9248f1946caf2f2a230",
    ),
    ("operon-glm", "1.0.0", "glm.negative_binomial"): (
        "ccb46506c1d9be6681832342538d807fff576d2780dc8fbf1b3e721de67096c7",
        "a512ffea5b3073a5c25c3db9ce7d6de658442a30a7fa246709cf20ebcf678344",
    ),
    ("operon-glm", "1.0.0", "glm.poisson"): (
        "eaccd0723b4b3a5136540bcda8656dde5894eb404d835385ae43fedafdb8fa97",
        "3e24fb838a1e3ac4300af3efcd7f0d3daa705e6e0d3bb9c85dd175e2de0b695a",
    ),
    ("operon-annotation", "1.0.0", "annotation.expand"): (
        "91e593a0c9405fb88af13e0f9b2268b2290e70935d69866b70433f9432cc7491",
        "62b015c2c096718db459453fab0be2eaebad91ef301f179de5a7cc8a4550d83d",
    ),
    ("operon-alignment", "1.0.0", "alignment.join"): (
        "14106548ad64f960b1a41dabbdee072a5fa48ae342144f9300e5da354db99d0f",
        "5dc3cc0ac06678041d9961f1620cdb5c0c67c567c22bb1939c8fb7f1b9a3eb93",
    ),
    ("operon-binomial", "1.0.0", "binomial.interval"): (
        "6f9458711564d806e2536d37307ebc73493cc969ce85a9861161e20531359c7b",
        "b68388d09deb99b676f3da146cc8c448a5ae638ef1dae6d4baecd2a2810ef231",
    ),
    ("operon-posthoc", "1.0.0", "posthoc.conover"): (
        "d3aaacec3f121aab4d06a5b7bb698c65ed553b8c2316f5139d9ec813300d9275",
        "b76404903a96b4d16fc97e023e665080a048829f459556d7c00f9336dfc4bcc0",
    ),
    ("operon-posthoc", "1.0.0", "posthoc.dunn"): (
        "eca288db6c13901ae4c6bb860e1e9ed01ea1228bba78ec29454e8f8d89ff50a5",
        "a48a55f72b6fb92fb9af7f900e2ffb6fb54c8f3b4b8041aeb0aa17e3e4a4425c",
    ),
    ("operon-probability", "1.0.0", "probability.correction"): (
        "cda36a2fcb86e316149bce3c398472548a55e24136989214cb44ff9dac3a59a7",
        "4a746f9c2e8b43c5f391517b59f7dc01bb3b6628985b417401fca1e467184759",
    ),
    ("operon-probability", "1.0.0", "probability.fisher_combined"): (
        "a8b5e8f9c0580ac884b0e73ee7eeadef82df847ba4b8e9222e1539bd4a38b7d8",
        "3a43aed141098e7b8d59f8f84879cf28a6595d584883422e99ce9776248f1b76",
    ),
    ("operon-probability", "1.0.0", "probability.storey_qvalue"): (
        "c7da095b2703a07a087374de186fe3bbd2c024fcc4103530ad8b92d7fd9caf39",
        "f3dcf6fcb59da628affcfc3f32154fbd738de1848569fdf34464a0515ee8ac87",
    ),
    ("operon-partial", "1.0.0", "partial.pearson"): (
        "16aa9742fd895e59ec71112be36e9be76b5cced899da0d35320850cb592af828",
        "c85df25e420e585bba3776937365af44095ad049f924551363f5af44e3b8a0df",
    ),
    ("operon-similarity", "1.0.0", "similarity.sample_matrix"): (
        "badd6dd72e3c635240782f1f4a198eba8e9335a32ae30c3e2c8cb6c3e43e6904",
        "eaa39968f15b5e1e9d304522df1682fecde67b0e3c09773eea8a257b4aea6a28",
    ),
    ("operon-grayscale", "1.0.0", "grayscale.otsu_mask"): (
        "63bb037a58180674d904f7d5b6b7178f1408a93eb1d25fe646a779355232059c",
        "f28450753bd38bc9a7ce8aafa3583386ff310011e90f3fffe99693542082743f",
    ),
    ("operon-calibration", "1.0.0", "calibration.calibration_curve"): (
        "4eeb79736905d68e69cf2a50a8921b105b538a96a1405f25e8734f5bdf0ed9c6",
        "7494ed8a2bc1b591ed4139daa8a9c6436b596206650270c8ffdb0a9949ad4246",
    ),
    ("operon-calibration", "1.0.0", "calibration.calibration_slope"): (
        "d55b1c61501efa95cc01af8e0a937e48d9e0fa821ec5afe04dd1590fca9c431b",
        "3df5ac48255d96e53c898dd001bae8e839d25eea9fc1fd961cddaf447a754740",
    ),
    ("operon-calibration", "1.0.0", "calibration.hosmer_lemeshow"): (
        "3a7b0982b43f7d1fe4a0cc53c4417319fdf19daa0745804d0f11bd996b7e18fe",
        "225bb5ac9189f0ad74962b1ca970ca16a29022b4fb972bf900c5f8f4d9f80000",
    ),
    ("operon-agreement", "1.0.0", "agreement.bhapkar_test"): (
        "ab7033ef4b2f4178079aa864ff7f20a4da01185a3c57e474711e1aa099f9d07a",
        "cd58481c60ef9ff9957112b24bdf9aa2239a4c3100d12d2a8d34d4397a277973",
    ),
    ("operon-agreement", "1.0.0", "agreement.cochran_q"): (
        "ef5877afe341313bf90c84b6c9d2b86e974f29dfef699255b63d85c8062aa895",
        "fb7279441e78df64201ea7faefeea7db490fc217ffae7bd713b046b2c58579a5",
    ),
    ("operon-agreement", "1.0.0", "agreement.cohens_kappa"): (
        "0336e04f26f1514aa3d0053eebd6eb3330c872e2b3430a6943daaba1e880837a",
        "60d2616ed0a42f6c734b15d29563d6003132204677affad8b938a1e22399b340",
    ),
    ("operon-agreement", "1.0.0", "agreement.fleiss_kappa"): (
        "e839e9a0d775cfeb23371f09a17b8970388ca9172c9dadd91e2f427b56675f20",
        "ebd845e3779082acfb9448cb3f279a786937a25f4557521b2fded19088dc64a8",
    ),
    ("operon-agreement", "1.0.0", "agreement.stuart_maxwell_test"): (
        "44ccd90c05a539eb20d825484fe94da6c988f7285c552fbed165b6d0d3f10237",
        "3cca80679ecf5c9b88009e9114f83288e4eedd2684ac624d0939660f3ea9d19d",
    ),
    ("operon-diagnostics", "1.0.0", "diagnostics.breusch_godfrey"): (
        "5c292424e7d8823947040de9cb59c26fa8df22ec90f684e1ad621ea83508bfd8",
        "91abad03ea7c2f3624bfdd76db7b62d61ac75f469e28fa3ffeae0ac33e75161b",
    ),
    ("operon-diagnostics", "1.0.0", "diagnostics.breusch_pagan"): (
        "cea5fa2391b13b29b17b77ba68d1444a7b2d2cc8b1bc8b1d1a2b2b46fa47ccae",
        "b5ebec759a1bf2bd7d7652c0d380144613c4c93e9231a01249f9210fe93676e6",
    ),
    ("operon-diagnostics", "1.0.0", "diagnostics.reset_test"): (
        "c502d4f6a6f2dc004e9ff0ef04d8e0c9153120d5dcd99b8d549be47201f37c6f",
        "d1759bbda9798224786ae2e6fdb28f7dd4245db73018e4b77a9a834bc1b3769d",
    ),
    ("operon-diagnostics", "1.0.0", "diagnostics.white_test"): (
        "20867ee8a023e2e4836ceb095cfa5db473728e71fa716de622e0507aa1d31d5e",
        "2a1eb0e0c79313f03b6abcbf4516b36968a76d4cba63275137abf6524d66fb2d",
    ),
    ("operon-association", "1.0.0", "association.cramer_v"): (
        "728ac6a0bea46cc32893c9ac734b76bf070b801f1d1a1f66a0021914b7ec3611",
        "9724e95bd755bceb9b6735715856214a184880a9f05168024472666c28d2a76d",
    ),
    ("operon-association", "1.0.0", "association.kendall_tau_b"): (
        "06dec13a3d48a26e5991ad47638eeec0ac0ba9c206baa422f17317955c05e340",
        "5678461ba497953e0a186d680aed0feafcd9a490e656eb9887376d13494fc5d9",
    ),
    ("operon-association", "1.0.0", "association.pearson_contingency"): (
        "01e8c99f02d8bbb63337b410d8bbf6c0ea003a8b9e91ce31b37bd0ccb914afd1",
        "0b3c20c5db8ebb87522122ae46ad3ce61a8e39c6cce151c42280e7134330bee5",
    ),
    ("operon-association", "1.0.0", "association.somers_d"): (
        "20c73096714bc7270d414b401fddd5c6878aceca5943e5857de97662207af073",
        "5a9b8fea7f6c55903c649bbdf5f97845dbceef1751582665432195b4d367700a",
    ),
    ("operon-association", "1.0.0", "association.tschuprow_t"): (
        "6d42f0fe55ea633b57e77bd58f213f92a6bf3e04d94414f30cd4ccbdcd31af8a",
        "8157032a90797a55ecc641f913923abace11939a8e8dadcc4f8502165b6236ed",
    ),
    ("operon-twosample", "1.0.0", "twosample.ansari_bradley"): (
        "53ecaa65ce89bc9e7e63fa9f1f31b47480262149bb0444324107831050580a99",
        "a7f29d1ab843409296df583d1465dfaa68167373aa19d004e8f6dd4c8a8d1319",
    ),
    ("operon-twosample", "1.0.0", "twosample.mood_median_test"): (
        "fc66ca90eb86277b5fe25351a152b2dbba78508deb562bebf3ced143e1e2658e",
        "a635587d769892b936259979e36aad239b82f34412e87896a40c25663201df83",
    ),
    ("operon-twosample", "1.0.0", "twosample.mood_scale"): (
        "28c928674cd5f2d16ba796d4172bf1da69b3a5f7bf8ca7c1124be36c0a00c15a",
        "3162cffc5f853dc02154ad5a6c1c37ca2e66eb6dc90921ad55b6630a582f2476",
    ),
    ("operon-twosample", "1.0.0", "twosample.yuen_test"): (
        "6c538897516159f38a910aac2dbfef60b83aa212a92c6950f4370770e50dfd0a",
        "666407a9366e403649832dde65b0d3a68119c37256c5d7d85329453f7e729a21",
    ),
    ("operon-influence", "1.0.0", "influence.cooks_distance"): (
        "513dac2dfa5b74071171fee26ef3b91164bd16ad0997bbe8a0c3d17cadcaa97c",
        "984b19c3dc9525bd9f6bf247e687257a1680d295a3399d72717b16d963fd21aa",
    ),
    ("operon-influence", "1.0.0", "influence.covratio"): (
        "ca2c5d63e6c1a7bd59ba3a41377a308c52053696ca8531c48aab7e757eff7144",
        "0ee05f20e39de045e89ac7bf237970e7bf1494186de97ab92d5eb1c904ec1b27",
    ),
    ("operon-influence", "1.0.0", "influence.dfbetas"): (
        "18ed392fe6ccfd1a55f933d992374f7fc276e2ffe6370b4c60c747fc910e5ccb",
        "de46b4f6b96e0f5dbbc7b5d4946290f90f0e6500b728685d1f09be5b88f3c716",
    ),
    ("operon-influence", "1.0.0", "influence.dffits"): (
        "b1aff4bbb512dcb797766713604123d3407e5fb3659335656b6d972f6527c1d4",
        "cf077905064a1c732b364173c1f089d8fde41e13896299283a15f95d1b81cef9",
    ),
    ("operon-influence", "1.0.0", "influence.leverage"): (
        "1e4923c63abf3d046c06929c45bce105afe0475e7bc4234c399d16a94b8bab6e",
        "258e477dc0ba32e60383c85856f304dc775b270e4ba61af06e687f3231015554",
    ),
    ("operon-influence", "1.0.0", "influence.press"): (
        "19e58b8a30513f3904ca85ce1697df1aaf6062207ff201788f0a6d35931f11ac",
        "933f95711c7157766b5fa41c29ef3a45fec6193885d82837f2f00d39bb3b6d7a",
    ),
    ("operon-influence", "1.0.0", "influence.standardized_residuals"): (
        "916397cb8f83e921b41d023163b695aef4dd3e4b8382b7b06bd3277da3ae95d0",
        "5741367af927956b7c11f15623614df25295e63680b7bd5e25831d98f01588d8",
    ),
    ("operon-influence", "1.0.0", "influence.studentized_residuals"): (
        "d6336d2868e307c49566da389820440796240a99eb83fe0a848568196b4414d4",
        "f001db5758fc9ec76545a8ad1dcbdeb5b68b210a927d8cca6e843097f75ddd36",
    ),
    ("operon-classification", "1.0.1", "classification.classification_metrics"): (
        "008b48d89ceede0a380c07267bdcc41cf45c936a5f08cfcc7eaf2656e930995f",
        "9b3804c51b92e2453625e84a81f68d9a3f79abb16309b5e229d1c94f54cfa331",
    ),
    ("operon-classification", "1.0.1", "classification.decision_curve"): (
        "3ba40af114f3ca5c2eb1ce60039609a5d25641a88d4be9a70e1169ac68210025",
        "a983b46b32ecf0a87f040d98957b87b88b80920f4af4fc25c4ea7839f7283c42",
    ),
    ("operon-classification", "1.0.1", "classification.delong_auc"): (
        "7b3288785a0491c7d0cbb1c55b32fa3e11e857fa322b4d46a43a4e330c998b4e",
        "f5b5ddf0360dd231c78aa03e0a3b5d34dc8e8324bbf54c9520006031e28cd843",
    ),
    ("operon-classification", "1.0.1", "classification.precision_recall_curve"): (
        "03a19442cbdb5c57195ca07f98f8d00014987804f9afb2186c0a93e92a786ba5",
        "c3ed9afba791596a5da07c749a9a94b85779eda38fcbe127484946c141ca224f",
    ),
    ("operon-classification", "1.0.1", "classification.roc_comparison"): (
        "89bd968daf9956debf4dbea256d023c24f0a519c6cdb236309598a05790444e1",
        "fcbd4fef04d5a04c86135c24f025cd187062900589f40f3729df5698831f18f3",
    ),
    ("operon-classification", "1.0.1", "classification.roc_curve"): (
        "229b7999a0624a51f2daff59cd545760d323b29d4ca8a0272ea37b1393e74cd4",
        "e807d8520ceec1568820740b9b6e11556c471abae294727860ab482bf4d98b11",
    ),
    ("operon-classification", "1.0.1", "classification.youden_index"): (
        "30f4339658c492bd12b1a1f721e818efcdcda991ef6691a55fe0c2517be81344",
        "17c8281bae232fae787112073b774b08eeb8299e53be7d7c3d0ae0769bec5a4f",
    ),
    ("operon-matrix", "1.3.0", "matrix.cpm"): (
        "b115e926feb77fa5072bb7cc9dea6f38f0c5aaacf82d64411b101f6c9b243e9e",
        "b89a7ebe25137266268f86375938620f83d1cd1b771c8b7281922fe6eac04b6e",
    ),
    ("operon-matrix", "1.3.0", "matrix.read_mtx"): (
        "38f2bcebde379c75137ab2966544abde3b341d0beca3b5f303667b338f86cdba",
        "0ea7486e6fb96e840338da8359304a2355ced52ce7c8089ee77007d93e99a874",
    ),
    ("operon-matrix", "1.3.0", "matrix.score_difference"): (
        "3e14df28436df57de27c74069f8238109e38817dd110f0868410a8d114b99774",
        "e01b309f9b6d83d214ff7af8696b758b4d182cf4bb5c517ca6514e4cf976c659",
    ),
    ("operon-matrix", "1.3.0", "matrix.select"): (
        "985434708810944684755cbd984307ebdb616f5ceb53f402e313e334c55f4b7f",
        "e685fda5f26396810fa338f4d3ae1987fd4213410197ae6e9fb6673de92eaf01",
    ),
    ("operon-matrix", "1.3.0", "matrix.to_mtx"): (
        "0fe92c22b0938b0a01c6b8d7322ebc446a58be9a75dc92e46ed4a967d4ed41b5",
        "06fd99be23d808082aca5b0865bd602babdd9bb0782c55e026a2382c860f340b",
    ),
    ("operon-partition", "1.1.0", "partition.adjusted_rand_index"): (
        "9dc3dbae374bb7dda6f0b30d48061e3146f6b578d75f64eb4421c7d5b85fdd4a",
        "82ec61c68ef23d67787a6eb2dd77ee1d42438c43d52ca3eaaee08913e47ff69c",
    ),
    ("operon-partition", "1.1.0", "partition.fowlkes_mallows"): (
        "ff7040ce0d90bcdeab17ff8cfceec346621d867e37bd5b564b7c324cf21b0def",
        "7af47a131689deb71f49eed95e77d262cdbedd79477e5d9afed810792ec5ea1f",
    ),
    ("operon-partition", "1.1.0", "partition.homogeneity_completeness_v_measure"): (
        "e19f063c99587056811005dc1d3443218cbd254f8253278cddbb882d92e81fc7",
        "90b0015df3e658640bafd3dfe7c9b9907bbd1ae8f8b5ea1e25e6840e9da61d60",
    ),
    ("operon-partition", "1.1.0", "partition.mutual_info_score"): (
        "c65a96c8280f1206dd00a3fb669b32eb8abe613a0a3f9bbc4d6540b2cbdace37",
        "c38e17148fa23bee188a34cd676352826cb083923a48cf21958d358b052defc8",
    ),
    ("operon-partition", "1.1.0", "partition.normalized_mutual_info"): (
        "4ddc80963a0750612a8d5364c4180e8a35306658650d10e7e81be398a5b07e36",
        "56c19e413cfe660aac82eb55610e5c595f4a369db8555a7b014ee4d81bb6df43",
    ),
    ("operon-partition", "1.1.0", "partition.pair_confusion_matrix"): (
        "a958b3218164ee4884cee8a8bcc039ee149c1532985b25a24516773bb14050e7",
        "c1f4667ce3d16b30f8ac09aba53d530d3fac36008cde957af636d549035a2845",
    ),
    ("operon-partition", "1.1.0", "partition.rand_index"): (
        "aff578d73e41459c9b3bd75e9bdeec1292c1d64f70fd73c27cba4124a93a4be1",
        "7d20742f0aeb36c8216b573efc602eaa9de2a74adc55fe93baca1a3b9cc847f5",
    ),
    ("operon-partition", "1.1.0", "partition.variation_of_information"): (
        "12927567a129bdcf0d24afc8d9c623de1031ab90f427196dcb0aca28035bdce2",
        "b2753177b57a3fe41e77b95d5dfed65d5ec9beadf8025906f778be203813fc42",
    ),
    ("operon-seed", "2.7.0", "operon-seed.describe"): (
        "f650179c3026c1910cabade1ad52184b2efa21114ed3203c550cd3d6046e2f1b",
        "eb237bada4f97b2f5d55820a49a127e7669ddb4e8db810a6837042bb7e60cff5",
    ),
    ("operon-seed", "2.7.0", "operon-seed.impute"): (
        "c334dca5059f16ad85faeacb109730e53adb1cfdd61b2d37913116183e11d1ac",
        "aedf24a95311b9fb5670039037e099b030a8960515d9404a82804d61eb83fe05",
    ),
    ("operon-seed", "2.7.0", "operon-seed.log_transform"): (
        "b707bec333ac3b491436596ac3a21b48519c5255371741a63fa9151bc4580451",
        "2aa32e8d2c0003e9cfa02d5f0ccadd3582e255481590dc70a5fb9cd1e4745921",
    ),
    ("operon-seed", "2.7.0", "operon-seed.min_max_scale"): (
        "4658e8fbc128c0c224dbc2fc40cc575bb9c5811d9d94c0e9774df5b97bc4e2e7",
        "9e87169922c06d6423ceb7aea3fb127cd97e2374b7ed1956b2fb4629957726c4",
    ),
    ("operon-seed", "2.7.0", "operon-seed.missing"): (
        "c9f4a35b2c6b8399c3fb5bc4fefae640afa1952ac506ebdb1c5925234c578202",
        "71e5e990a1c4d882d1ba65550c98bf34e6164cd8f321ddbd19a41690699c996a",
    ),
    ("operon-seed", "2.7.0", "operon-seed.rank_transform"): (
        "7788463a7566744827909a8479b0b565ad2c0da61efe04feb70f66d4e90bd391",
        "eecc5a4b1a86be428b537b6087409bede6cab98476504457a8bdcd922d0ebf3f",
    ),
    ("operon-seed", "2.7.0", "operon-seed.read_table"): (
        "2b8f376597a78f8b017a995d2bda8823e394017a106fa0667f9d4365797e1dd4",
        "8fa7f3103855179cd266c799dcdb33932bbe452d032f3a45271393a42a2a4660",
    ),
    ("operon-seed", "2.7.0", "operon-seed.robust_scale"): (
        "171b601053c40466c28f021daf71ed27a56818ba3df6a7e54f7264da8a721beb",
        "feea35dc5bfbf51f7038156b6f3ea34ded65b6eb5825ae48c351091173856a5a",
    ),
    ("operon-seed", "2.7.0", "operon-seed.scale_features"): (
        "a644e7a0fa10237e33e6f6bdfa1d945e193dd574f1211c1f1dc8de066fd5107f",
        "5ae45c28378b288a3b7ea055d78764b207bf7a8009ff0f49b7064b3cd350734f",
    ),
    ("operon-seed", "2.7.0", "operon-seed.softmax"): (
        "5218136f8c022bca351b5dc9760e281d5b6696ba9380048a900790d001e5d2cd",
        "4a40ac28c728bc1c370320c2921e2b01be1b7b149ec64e32b94efc4898b59c73",
    ),
    ("operon-seed", "2.7.0", "operon-seed.to_csv"): (
        "ab0c2bb3b0845d298d2aba8cfc8d3e1c68ddb514dcd6eb79eac2c3c401de2037",
        "509de3c5c42d9fe35c11eb16772086f5a314439425a9b6d6e6004796f4987e82",
    ),
    ("operon-seed", "2.7.0", "operon-seed.transpose"): (
        "24fed4c1835a468da50896a81ad9ccfcaea254be91cdd5152a1f33f150888fdf",
        "de1923151c85125cb24e234c4ee564d47a7c5218872b806f887daddd40fcc9ba",
    ),
    ("operon-seed", "2.7.0", "operon-seed.winsorize"): (
        "6718530986cde30d777182bfaa5c82449b41b3cf0fe107b182595d58858d64ec",
        "d47556644cf32e77cc1ff789b2007f90dca1ef01a4f190184da8bf93f6d61bce",
    ),
    ("operon-seed", "2.7.0", "operon-seed.zscore"): (
        "e9eb59a367efd4ad1d4262d065b7993ebbdc5ee3af8ff97128cbcfd4bc7339c3",
        "a65e43ea957cd91076d4a46664b551a0c7fc154c9a97dc7e6990a87361fe7684",
    ),
    ("operon-spatial", "1.4.0", "spatial.agreement"): (
        "287ba3bb4688791b9e5ab7f1d0bb503d11f62416f535e5b2947dbb9263ac9801",
        "13b0311435b5d2cb97a28a9fa4429384095d6fce4e71bec1937363eab00309c5",
    ),
    ("operon-spatial", "1.4.0", "spatial.neighbors"): (
        "e9a5d5b674a2e32274d8b9009a7c5e781bcfe69247d334dc6a3c126ad80c7eac",
        "b9a1361866f71032fc86467aa8bee60e1efa3d393b101e420a6907018da11b88",
    ),
    ("operon-spatial", "1.4.0", "spatial.normalize"): (
        "36ea1073c887065668ca33844c0721569b13f6769f808bd32cfa2abdd803c358",
        "61f1b8f8d35dcabb3c419ea7515450a3b76b09c9c43e7064a5465286e00649e2",
    ),
    ("operon-spatial", "1.4.0", "spatial.partition"): (
        "9e6ddf214b8af4db3409f69d59631d1498a0cc387427cf44ff18628355578ab4",
        "cabd6a0c3b2b0ab57cefc20f92e25a13d9aa437f23e45609e1bc211a89500c7a",
    ),
    ("operon-spatial", "1.4.0", "spatial.read_reference"): (
        "7b34a9457b00c8425e91b7d2653c56b9cfc2e861215f30394f187543321bbd0f",
        "0800ec83586424d4464cbe769999477e3011f18b5054eae571490c5383f09ba7",
    ),
    ("operon-spatial", "1.4.0", "spatial.smooth"): (
        "2968a5192c0307d881991ce3ed6e418a3c1c7951cb6d47890f910000c54a0d69",
        "50cdf9ce2bb45cfa6a8b0766d5e93e88e2022054dc671c7caec502f456621688",
    ),
    ("operon-statistics", "1.5.0", "statistics.agostino_test"): (
        "13492145f3ee4baeb65f7bed676fe100d7835993e36a8b323e7c429ec6cb5318",
        "5847ca640191462674aa3f48279578c6f9b8b95f5d9c5beaaafba1baa4321ac1",
    ),
    ("operon-statistics", "1.5.0", "statistics.anova"): (
        "3b340937f2baec8413fd2d25ec03ef2043ffa484c14003718e7ece92fbb30674",
        "60b1e86c18eb2e4a331bcb132d2fc4c89c4385117b903e7fac3fd08ae6a23612",
    ),
    ("operon-statistics", "1.5.0", "statistics.anscombe_test"): (
        "ad26c7c5395762bd63f860d84984a1a6d2a0ea464a9f2eab85713298efa69b1e",
        "cc5ac18b393f59fa7664e001c3f05bbd84b70fa0863e4d4619d02f746d12efe6",
    ),
    ("operon-statistics", "1.5.0", "statistics.bartlett"): (
        "68df3a6a44c6fa2e5f9485b7420d6545f37fb10aaa8682b005521d4fcd664fd9",
        "19d3750c19f722f6e665678e01bd1fdc44690c7135e427f28caa5817de119f2b",
    ),
    ("operon-statistics", "1.5.0", "statistics.bh_adjust"): (
        "59fcd23180bb629d9b6609712fde3d2b6e4f1a69abb3667d54e17117a90e3e37",
        "d7e89dfa5affb82f0ec30de76e55535420ea7229d6ae48528e0f25de06e98428",
    ),
    ("operon-statistics", "1.5.0", "statistics.bonferroni"): (
        "aea729a281471eabdd69fba7bbf0ba9e06109a7d606d2da380b553c3a5c7a968",
        "72e2420ea5ed54b5e2777e06e8a6338073f119b7daf4d7d34c4a119281dcfe5d",
    ),
    ("operon-statistics", "1.5.0", "statistics.by_adjust"): (
        "994091fd94fe32ea00776e9af8e1273bdfe4d5d0e7ee0ef01833136ac8c1fc72",
        "1de3ec0b9930d136e585e56ed7d2761cb83ecf0dc8a6696759a9208dc1a20001",
    ),
    ("operon-statistics", "1.5.0", "statistics.chi_square"): (
        "bcc855845a73b78bd8ef9ff8461f351d91e316d8b1b17833bd5ab2df5068e798",
        "c6c56d24ea7e9748593a5946ad628d5623f0b61300d88b0ce62e384b14a69676",
    ),
    ("operon-statistics", "1.5.0", "statistics.fisher_exact"): (
        "b985fe1776470ce48df5f309d5ce4b3a4b9382701ffb9cbd05caece2bc1c9755",
        "349d555c614ed437674e8cf804e6ae93cd90245180fd4d7d90df722b146b349b",
    ),
    ("operon-statistics", "1.5.0", "statistics.friedman"): (
        "91e65661e06587999f0fff1561421e073023f90f17bbc88218af9dd9b4c331d9",
        "d99b40d2d5d088be3c1fc4c9892c9f81b4a822d68f091be7e18df911b27b5315",
    ),
    ("operon-statistics", "1.5.0", "statistics.g_test"): (
        "f74e153d5e2dc69b4fb62a1fe4c4d3407e86c1da4a2b98735ec3b82b77860e5d",
        "6414e4e842a19baa5fb90dc39ffbd5fa6c76c3cbe4a0d96e91ecf5afec576390",
    ),
    ("operon-statistics", "1.5.0", "statistics.holm_adjust"): (
        "40fdedeeba5f73b795d9e4382b1730991bfb4353643f1d7b6089d11b067de98b",
        "104ff26b3d2dce0b5d7ddf9daa676db235c7deaad6fe866932dbf9239fb63d29",
    ),
    ("operon-statistics", "1.5.0", "statistics.jarque_bera"): (
        "5ed4c1c21536ec97d4085836cad2df0a50c848a1ad51bd6ae3400196a80ec84e",
        "3950f5e588ee0bbbd596b5873466185dc1977bb23317352ad3209e1c31ead90b",
    ),
    ("operon-statistics", "1.5.0", "statistics.kruskal"): (
        "da3aafabf8132edd88bf51e6902cd05d302682e1e0fa174972a8b40982c9c28e",
        "701501378640069c2b1b2a99cbbf464bdd33a640cb0d7993c8ab4f6374a7e65d",
    ),
    ("operon-statistics", "1.5.0", "statistics.levene"): (
        "3217d51c76cfcb957fbcd38265888a2403dfb87076da6c7c1c3978479bd2d43c",
        "80e3772b96347660a993ce6c4357c7fed159eca9695cee9848faefb2d3d2c9c3",
    ),
    ("operon-statistics", "1.5.0", "statistics.mann_whitney"): (
        "e566931c9816ef516afc19a431cfa6b055e6a9a5df01dd74212d68eb36f889cc",
        "845f93131ab4a4f8cea2b06ce48c6e606e1b1403d394c85b4467d9081930d9e7",
    ),
    ("operon-statistics", "1.5.0", "statistics.mcnemar"): (
        "877618e677ed3d4d96e1a6e08eb1bb30f2078e875a373f11a06bd6de6357711e",
        "d851ccdfbcda0c98d852b90c8d7778fa018868b7bf581f011d840fa53340ab5c",
    ),
    ("operon-statistics", "1.5.0", "statistics.normaltest"): (
        "08e698c541bfc558bf885baa5ff66ed81a1b8b8ddebc58dd70187636d2b975d4",
        "053453a941e2736a312eb00c307088f89219247ec17e02697d9494f59faf12ab",
    ),
    ("operon-statistics", "1.5.0", "statistics.sign_test"): (
        "83fee6900e48423eaba05747e90ed494776c717289858977ebf34342b31fda62",
        "6925b6839d34a77b65eb8fe837c0f2e186a19430fc5831dc638354c5cf3f759c",
    ),
    ("operon-statistics", "1.5.0", "statistics.ttest_independent"): (
        "d63a752a25a88db71abd1a1ec51dd977d479cc1db375c2572eec7943e1481b6f",
        "782d4d3b90826a4209eb05311b81daafa6cb2b5bffbb24a2b3e9c0ae58643865",
    ),
    ("operon-statistics", "1.5.0", "statistics.ttest_one_sample"): (
        "aa31ade9b63b5cda80eade0c386a4391f1db100710b19bad175c07799e1903d7",
        "b70a177cba583b35d69418750c899891ff4bfeea892f7fac60f082b46d05b70e",
    ),
    ("operon-statistics", "1.5.0", "statistics.ttest_paired"): (
        "38439590887b06f880e24b5d8261baa1f3eab538fb18211237b1c57bfd95963e",
        "560e60a07fcfffeab8ab23ae747629a1b07569e9c3479b3d64fe796ec3cd5520",
    ),
    ("operon-statistics", "1.5.0", "statistics.var_test"): (
        "b9e9398277820ccdbd52dfb492e08ce6d2414b7c3b97c3c820c0573c3aa7ab34",
        "e7dd178ff28d3042016cdda7d8835a1b10b6cb3083374716437f5a89a3037fbf",
    ),
    ("operon-statistics", "1.5.0", "statistics.welch_anova"): (
        "004da4152d4060acca4e5fc8ffbefdb21675599fe3809dabe5848b0513cb6da0",
        "57bdb32ef7a07707db6992cafe78bc99afc798e3c41bafdfd1a2473ceef6e625",
    ),
    ("tables", "1.4.0", "chart.bar"): (
        "77ae220ef02daaa4bc9423de323361db6049e5afaf1be2a8f78f9f2967b48b2c",
        "de4469e7370c7c1d5cb53202da9a17ebbd1f76146c1f525ea1725f43fd08ce51",
    ),
    ("tables", "1.4.0", "report.summary"): (
        "04296aea27a35028466a69a7ac4cd89c11fdda68ee542fb1cc9281ad91a77a6c",
        "dda8a466e2f58643e508835e3a17fba067bb9ea1a9fc63a48275c9b265896128",
    ),
    ("tables", "1.4.0", "table.group"): (
        "222400a7b4751cb5d80b841e3c45a953b3878e125826ef0524d30b0054b46cf9",
        "7cf4715d465474eba6fed4eeacfab1ab707fc95ae5f6ab68605cc19664ccc5ce",
    ),
    ("tables", "1.4.0", "table.m49_region"): (
        "a25c1ad68a286a12a3df39c89bf0326244bd06f3d53f1c3a4a63994586371731",
        "b0552e1c544ff4cbdbb42979e1f399ec121a289f660de922eec8de34bc838a60",
    ),
    ("operon-partition", "1.0.0", "partition.adjusted_rand_index"): (
        "5cd9c92e1ecc261e71b2a43a0f6f40b985daf4d7154f9bbc4fb6c1e7e41cca37",
        "82ec61c68ef23d67787a6eb2dd77ee1d42438c43d52ca3eaaee08913e47ff69c",
    ),
    ("operon-partition", "1.0.0", "partition.fowlkes_mallows"): (
        "c34118f8060013732c10ea734d264168e577d7473246c1f9e507f340f3bb7b9c",
        "7af47a131689deb71f49eed95e77d262cdbedd79477e5d9afed810792ec5ea1f",
    ),
    ("operon-partition", "1.0.0", "partition.homogeneity_completeness_v_measure"): (
        "ac0191eeb6695cfb55f5b61b577ff75d5afc90c60d079d297a4bb571cd53e99f",
        "90b0015df3e658640bafd3dfe7c9b9907bbd1ae8f8b5ea1e25e6840e9da61d60",
    ),
    ("operon-partition", "1.0.0", "partition.mutual_info_score"): (
        "49d265e3f034bca8d8f60d8179438ec03c2d1b0eb9472f1209a490bca6325876",
        "c38e17148fa23bee188a34cd676352826cb083923a48cf21958d358b052defc8",
    ),
    ("operon-partition", "1.0.0", "partition.normalized_mutual_info"): (
        "da7f000de786084a26256a83abeaace2cd45bc559aa92692ef7641217933a1ca",
        "56c19e413cfe660aac82eb55610e5c595f4a369db8555a7b014ee4d81bb6df43",
    ),
    ("operon-partition", "1.0.0", "partition.pair_confusion_matrix"): (
        "94d51a50f09181a95f8f9d20476ac4072738546a60c4a1ba095719d076b17373",
        "c1f4667ce3d16b30f8ac09aba53d530d3fac36008cde957af636d549035a2845",
    ),
    ("operon-partition", "1.0.0", "partition.rand_index"): (
        "cc069b533fbfde41e2fe59161f21e552387dc364275b2da404ae5987c099e492",
        "7d20742f0aeb36c8216b573efc602eaa9de2a74adc55fe93baca1a3b9cc847f5",
    ),
    ("operon-partition", "1.0.0", "partition.variation_of_information"): (
        "3e4ee9754bb1b19b6f91932153ca85495352bbdf28eb83143278e8225355b06b",
        "b2753177b57a3fe41e77b95d5dfed65d5ec9beadf8025906f778be203813fc42",
    ),
    ("operon-statistics", "1.4.0", "statistics.agostino_test"): (
        "4f56b09cc1ff7fca90de23e7958c9e17022776d282c2f83835ff7415b96c15d4",
        "5847ca640191462674aa3f48279578c6f9b8b95f5d9c5beaaafba1baa4321ac1",
    ),
    ("operon-statistics", "1.4.0", "statistics.anova"): (
        "68d7b190862315a8e1dc08569f7b98549bf230903e24400cfa85a8866bdef2cb",
        "60b1e86c18eb2e4a331bcb132d2fc4c89c4385117b903e7fac3fd08ae6a23612",
    ),
    ("operon-statistics", "1.4.0", "statistics.anscombe_test"): (
        "4f11f1a41b1a6f11b1330e01439ab41c0c45511742b0c9d5bc93b15401588f47",
        "cc5ac18b393f59fa7664e001c3f05bbd84b70fa0863e4d4619d02f746d12efe6",
    ),
    ("operon-statistics", "1.4.0", "statistics.bartlett"): (
        "cdba379c72b049c8de286e0fb4be3443873a56d545526b5f4e6cf6094392c671",
        "19d3750c19f722f6e665678e01bd1fdc44690c7135e427f28caa5817de119f2b",
    ),
    ("operon-statistics", "1.4.0", "statistics.bh_adjust"): (
        "e2a48874d65d2d7b711bf8f0350fd680afedb1e6709f52618ca576e0a4452bd0",
        "d7e89dfa5affb82f0ec30de76e55535420ea7229d6ae48528e0f25de06e98428",
    ),
    ("operon-statistics", "1.4.0", "statistics.bonferroni"): (
        "2fece488cdc481d8ae3aedabe970719f4f219acfe569224901c1198ffca3699a",
        "72e2420ea5ed54b5e2777e06e8a6338073f119b7daf4d7d34c4a119281dcfe5d",
    ),
    ("operon-statistics", "1.4.0", "statistics.by_adjust"): (
        "12549b75230506f934d4942e519053b6fee2ef76b3a3670e46ff80f4f3b1d0af",
        "1de3ec0b9930d136e585e56ed7d2761cb83ecf0dc8a6696759a9208dc1a20001",
    ),
    ("operon-statistics", "1.4.0", "statistics.chi_square"): (
        "c7de7a6056dea4627353ff41fe4fc1abb81b7a5b1ec2711495cb8feabcdc7e54",
        "c6c56d24ea7e9748593a5946ad628d5623f0b61300d88b0ce62e384b14a69676",
    ),
    ("operon-statistics", "1.4.0", "statistics.fisher_exact"): (
        "59cb8f5ecb82a8ccec68482743fc77a508b18315436e53e8bd8651076201138c",
        "349d555c614ed437674e8cf804e6ae93cd90245180fd4d7d90df722b146b349b",
    ),
    ("operon-statistics", "1.4.0", "statistics.friedman"): (
        "783b1298cc5634e4fddb1e8eec3535497f0761873c71c34b76927b6b0800b816",
        "d99b40d2d5d088be3c1fc4c9892c9f81b4a822d68f091be7e18df911b27b5315",
    ),
    ("operon-statistics", "1.4.0", "statistics.g_test"): (
        "269b4d066b571c8dd862012c9ec6b47eddd282e4de51282b915896834a94e030",
        "6414e4e842a19baa5fb90dc39ffbd5fa6c76c3cbe4a0d96e91ecf5afec576390",
    ),
    ("operon-statistics", "1.4.0", "statistics.holm_adjust"): (
        "68774ad69becaf512268d9bb1618b0729b87734706ddc87ce58c258a8da63590",
        "104ff26b3d2dce0b5d7ddf9daa676db235c7deaad6fe866932dbf9239fb63d29",
    ),
    ("operon-statistics", "1.4.0", "statistics.jarque_bera"): (
        "3a7bc3e0f536930a75ce978059e885e776cbb68b8852e076261f43112fda455e",
        "3950f5e588ee0bbbd596b5873466185dc1977bb23317352ad3209e1c31ead90b",
    ),
    ("operon-statistics", "1.4.0", "statistics.kruskal"): (
        "26c7fb566b343902893d63eb958ab8c83d1dc1f7ca69d30aa297f1613627601e",
        "701501378640069c2b1b2a99cbbf464bdd33a640cb0d7993c8ab4f6374a7e65d",
    ),
    ("operon-statistics", "1.4.0", "statistics.levene"): (
        "0effb85da6b3f710079a75d76e5c9f656e9534807cd510685a29d3101083ad0b",
        "80e3772b96347660a993ce6c4357c7fed159eca9695cee9848faefb2d3d2c9c3",
    ),
    ("operon-statistics", "1.4.0", "statistics.mann_whitney"): (
        "5b029e10b53a9c10f8bca136e50ced08995a3eee0f725d71a32e36a497cc9fcd",
        "845f93131ab4a4f8cea2b06ce48c6e606e1b1403d394c85b4467d9081930d9e7",
    ),
    ("operon-statistics", "1.4.0", "statistics.mcnemar"): (
        "949361aa0dab20e0643273f8572cc58fded9a8a031cb476f2b46988d219db78c",
        "d851ccdfbcda0c98d852b90c8d7778fa018868b7bf581f011d840fa53340ab5c",
    ),
    ("operon-statistics", "1.4.0", "statistics.normaltest"): (
        "070e6428f5fab2edff61dfc8cdb6b25fbe40e2af759aa8d2db727c93eb1b7c79",
        "053453a941e2736a312eb00c307088f89219247ec17e02697d9494f59faf12ab",
    ),
    ("operon-statistics", "1.4.0", "statistics.sign_test"): (
        "18d75b936a74b813a0d14f6ede8270c7aa83107893ade6554ec6c94182ed4b36",
        "6925b6839d34a77b65eb8fe837c0f2e186a19430fc5831dc638354c5cf3f759c",
    ),
    ("operon-statistics", "1.4.0", "statistics.ttest_independent"): (
        "85f3d8b46fced0e175ad9e92cadc2bc8e6fea4d883edda0a2987eb24beb4a878",
        "782d4d3b90826a4209eb05311b81daafa6cb2b5bffbb24a2b3e9c0ae58643865",
    ),
    ("operon-statistics", "1.4.0", "statistics.ttest_one_sample"): (
        "60adffe482507d96a9d53a28b83e8f247f8acbb5fd1bc8bc5d5226c25d239f68",
        "b70a177cba583b35d69418750c899891ff4bfeea892f7fac60f082b46d05b70e",
    ),
    ("operon-statistics", "1.4.0", "statistics.ttest_paired"): (
        "970530ad50331380fe4a747ecf901195b5449f3a055a47ba18516b213d731a93",
        "560e60a07fcfffeab8ab23ae747629a1b07569e9c3479b3d64fe796ec3cd5520",
    ),
    ("operon-statistics", "1.4.0", "statistics.var_test"): (
        "38d69c144a8077892c856e31bf5b0cacc5b6a67416d637ed44119a7212636735",
        "e7dd178ff28d3042016cdda7d8835a1b10b6cb3083374716437f5a89a3037fbf",
    ),
    ("operon-statistics", "1.4.0", "statistics.welch_anova"): (
        "d227b0c18235cef008c9f5246259c015dc2cc19c6e01d1c370ee53ee67c3a76b",
        "57bdb32ef7a07707db6992cafe78bc99afc798e3c41bafdfd1a2473ceef6e625",
    ),
    ("operon-statistics", "1.3.0", "statistics.agostino_test"): (
        "4ed3b4fddf09273d5759d90b95e7adbeb9b7a938f9005bade4fc930880366a7a",
        "5847ca640191462674aa3f48279578c6f9b8b95f5d9c5beaaafba1baa4321ac1",
    ),
    ("operon-statistics", "1.3.0", "statistics.anova"): (
        "ece198c89d51be1aa218da933194ef1b22d9d3ec4f2ac7360e7658fa4371fd85",
        "60b1e86c18eb2e4a331bcb132d2fc4c89c4385117b903e7fac3fd08ae6a23612",
    ),
    ("operon-statistics", "1.3.0", "statistics.anscombe_test"): (
        "6cf4565f2cb7cbefbdcc917ce31f035a17549ca3c69a8b78c56cc286ec40dd3b",
        "cc5ac18b393f59fa7664e001c3f05bbd84b70fa0863e4d4619d02f746d12efe6",
    ),
    ("operon-statistics", "1.3.0", "statistics.bartlett"): (
        "70ddd950de8247f198c7518bcfd168dd6bca5565daafb4a08fe6b1f309310d20",
        "19d3750c19f722f6e665678e01bd1fdc44690c7135e427f28caa5817de119f2b",
    ),
    ("operon-statistics", "1.3.0", "statistics.bh_adjust"): (
        "9211a5cb813c94649f8f8006d934869a2407a0c0c75e90135baa220e0eeb03fc",
        "d7e89dfa5affb82f0ec30de76e55535420ea7229d6ae48528e0f25de06e98428",
    ),
    ("operon-statistics", "1.3.0", "statistics.bonferroni"): (
        "32869f16605d9958b71d4b31ba2657de16d5c4e8307d342d597b357b71135e6c",
        "72e2420ea5ed54b5e2777e06e8a6338073f119b7daf4d7d34c4a119281dcfe5d",
    ),
    ("operon-statistics", "1.3.0", "statistics.by_adjust"): (
        "c474afb31753aa8fdc0f11555ac0f67e8c9ad8f48381e7bd41eac552b9c4a3bf",
        "1de3ec0b9930d136e585e56ed7d2761cb83ecf0dc8a6696759a9208dc1a20001",
    ),
    ("operon-statistics", "1.3.0", "statistics.fisher_exact"): (
        "e4b4d33658c8be1adf78ce71bd971f8fdc97bf2034b82ba6edbf908e2452b788",
        "349d555c614ed437674e8cf804e6ae93cd90245180fd4d7d90df722b146b349b",
    ),
    ("operon-statistics", "1.3.0", "statistics.friedman"): (
        "b8ddc546d880b45d63d5db65c9732357d66d83d78f1ddc5cf05b2dc5e0756382",
        "d99b40d2d5d088be3c1fc4c9892c9f81b4a822d68f091be7e18df911b27b5315",
    ),
    ("operon-statistics", "1.3.0", "statistics.holm_adjust"): (
        "8bf1c5513cfddfa8f45db5ae7462d60a77e9e4a8d6bd6c42e92bcee798cf1a03",
        "104ff26b3d2dce0b5d7ddf9daa676db235c7deaad6fe866932dbf9239fb63d29",
    ),
    ("operon-statistics", "1.3.0", "statistics.jarque_bera"): (
        "55bca5bfcc89022bbc7a64e98836ac0ba56f5ba5b1e94e9cd2997e0ede648084",
        "3950f5e588ee0bbbd596b5873466185dc1977bb23317352ad3209e1c31ead90b",
    ),
    ("operon-statistics", "1.3.0", "statistics.kruskal"): (
        "3ff4d14d26c6b9b8c3bb656342a3d8a9e63c339b7cc918f265b3fae649bf1bcb",
        "701501378640069c2b1b2a99cbbf464bdd33a640cb0d7993c8ab4f6374a7e65d",
    ),
    ("operon-statistics", "1.3.0", "statistics.levene"): (
        "1cb51715e500677782fefc06bdde0e088de2624dba321aa6096b2674830d7259",
        "80e3772b96347660a993ce6c4357c7fed159eca9695cee9848faefb2d3d2c9c3",
    ),
    ("operon-statistics", "1.3.0", "statistics.mann_whitney"): (
        "97e1723b88320d51cb290f88f7416a2265e2bb6204e0cdfd13464595bbcbb940",
        "845f93131ab4a4f8cea2b06ce48c6e606e1b1403d394c85b4467d9081930d9e7",
    ),
    ("operon-statistics", "1.3.0", "statistics.mcnemar"): (
        "cd487b85bb1a819102f6dfe112357ef240dfedb42fc4b54d0e2e47e397623aeb",
        "d851ccdfbcda0c98d852b90c8d7778fa018868b7bf581f011d840fa53340ab5c",
    ),
    ("operon-statistics", "1.3.0", "statistics.normaltest"): (
        "ee6024ac80c6d9830c56cc8ea8d7d10d8d7d82fb024e020ad3cda4551b3df275",
        "053453a941e2736a312eb00c307088f89219247ec17e02697d9494f59faf12ab",
    ),
    ("operon-statistics", "1.3.0", "statistics.sign_test"): (
        "808a637596daab04416511f47e7bf02d7a575408f505e8b31679909fb20e1315",
        "6925b6839d34a77b65eb8fe837c0f2e186a19430fc5831dc638354c5cf3f759c",
    ),
    ("operon-statistics", "1.3.0", "statistics.ttest_independent"): (
        "7315ba728dea67ba9fafc2146c233a096079fc38bb6b283c21b9ab2722ada7df",
        "782d4d3b90826a4209eb05311b81daafa6cb2b5bffbb24a2b3e9c0ae58643865",
    ),
    ("operon-statistics", "1.3.0", "statistics.ttest_one_sample"): (
        "ae882ea58ce04b97ab2636c9dee82c85f54a20fc5250f6dbbdaa5119ca583485",
        "b70a177cba583b35d69418750c899891ff4bfeea892f7fac60f082b46d05b70e",
    ),
    ("operon-statistics", "1.3.0", "statistics.ttest_paired"): (
        "76f88e6db6fec7db6bc7a0cd10b6a7a581ef7b2ce2f92a5007f9acd9e8bc6cb8",
        "560e60a07fcfffeab8ab23ae747629a1b07569e9c3479b3d64fe796ec3cd5520",
    ),
    ("operon-statistics", "1.3.0", "statistics.var_test"): (
        "0f1a9908059e83aec023a3c92113008cc48abe5fdfef31b2df509bd636372b09",
        "e7dd178ff28d3042016cdda7d8835a1b10b6cb3083374716437f5a89a3037fbf",
    ),
    ("operon-statistics", "1.3.0", "statistics.welch_anova"): (
        "71507007192d63f1033a56b8b599f480e1b0b35a27945c35ce53f92941c8fad3",
        "57bdb32ef7a07707db6992cafe78bc99afc798e3c41bafdfd1a2473ceef6e625",
    ),
    ("operon-statistics", "1.2.0", "statistics.anova"): (
        "8e01a94303e17abe7350a120275816c2b9a124d09604abe9efe4accbae6e3174",
        "60b1e86c18eb2e4a331bcb132d2fc4c89c4385117b903e7fac3fd08ae6a23612",
    ),
    ("operon-statistics", "1.2.0", "statistics.bartlett"): (
        "18ea7fec7769290d4b6a999d44905bb642d9cbe4c7d9464c6dd82673ef7f8a44",
        "19d3750c19f722f6e665678e01bd1fdc44690c7135e427f28caa5817de119f2b",
    ),
    ("operon-statistics", "1.2.0", "statistics.bh_adjust"): (
        "fca2108004bdcf883e28907e70828ae3078d9fe1526321fb18b3fc0091edc9f7",
        "d7e89dfa5affb82f0ec30de76e55535420ea7229d6ae48528e0f25de06e98428",
    ),
    ("operon-statistics", "1.2.0", "statistics.bonferroni"): (
        "7c765a438b8fd81c023468d49b890d43fa92d20e7cef519450a94083dfeb15ae",
        "72e2420ea5ed54b5e2777e06e8a6338073f119b7daf4d7d34c4a119281dcfe5d",
    ),
    ("operon-statistics", "1.2.0", "statistics.by_adjust"): (
        "49477504c42df56f7d33ed650b2cce2f504f6ea9d37f013fc937de13518f7fc3",
        "1de3ec0b9930d136e585e56ed7d2761cb83ecf0dc8a6696759a9208dc1a20001",
    ),
    ("operon-statistics", "1.2.0", "statistics.fisher_exact"): (
        "41329be683c80d97377fa06417f3fd56b080b2a0c57c0fd3ae7e6f1216a26544",
        "349d555c614ed437674e8cf804e6ae93cd90245180fd4d7d90df722b146b349b",
    ),
    ("operon-statistics", "1.2.0", "statistics.friedman"): (
        "d10bd4a0b87f3e9534a1b730ceb0e7b054ac827c3820203ceaca9d56147d7b48",
        "d99b40d2d5d088be3c1fc4c9892c9f81b4a822d68f091be7e18df911b27b5315",
    ),
    ("operon-statistics", "1.2.0", "statistics.holm_adjust"): (
        "1412a5eeaad5241dd8eafd901accb2b34b7146d053e421b1906d2382fcfe50f2",
        "104ff26b3d2dce0b5d7ddf9daa676db235c7deaad6fe866932dbf9239fb63d29",
    ),
    ("operon-statistics", "1.2.0", "statistics.kruskal"): (
        "e83830d948b1e0cab793f43226b4158a2aabcbac7985c0cc29e3c1cf7d4a6c97",
        "701501378640069c2b1b2a99cbbf464bdd33a640cb0d7993c8ab4f6374a7e65d",
    ),
    ("operon-statistics", "1.2.0", "statistics.levene"): (
        "bb8918d0860157dd6a11ff859f872d4aa2ce5490e19f91f65103f938ff47f90b",
        "80e3772b96347660a993ce6c4357c7fed159eca9695cee9848faefb2d3d2c9c3",
    ),
    ("operon-statistics", "1.2.0", "statistics.mann_whitney"): (
        "26f5173af424093e6ca9853ce78f1cce23e264cc08b918955d1745a285567a31",
        "845f93131ab4a4f8cea2b06ce48c6e606e1b1403d394c85b4467d9081930d9e7",
    ),
    ("operon-statistics", "1.2.0", "statistics.mcnemar"): (
        "e0b1eca3b4ad704f8fd583260a2e130fbc5a875774da3fda0b45a8cdb8a97468",
        "d851ccdfbcda0c98d852b90c8d7778fa018868b7bf581f011d840fa53340ab5c",
    ),
    ("operon-statistics", "1.2.0", "statistics.sign_test"): (
        "c63125cd6c3557edf16f0d8e0e12ace35729cb7fe0cc66ee7d7f83261e6e7dfb",
        "6925b6839d34a77b65eb8fe837c0f2e186a19430fc5831dc638354c5cf3f759c",
    ),
    ("operon-statistics", "1.2.0", "statistics.ttest_independent"): (
        "e04526c978201d30fd09d9ea6fea1d80c567e47fe5148fea9e7d6fc11a29eb5d",
        "782d4d3b90826a4209eb05311b81daafa6cb2b5bffbb24a2b3e9c0ae58643865",
    ),
    ("operon-statistics", "1.2.0", "statistics.ttest_one_sample"): (
        "0da57fd1d4a9be17ae517771e6d45d22e6622e830547b475a554b2322b514475",
        "b70a177cba583b35d69418750c899891ff4bfeea892f7fac60f082b46d05b70e",
    ),
    ("operon-statistics", "1.2.0", "statistics.ttest_paired"): (
        "b1090d69518aef82b1dc9b98257560474466c440405ecad595927f8dfcd91f6f",
        "560e60a07fcfffeab8ab23ae747629a1b07569e9c3479b3d64fe796ec3cd5520",
    ),
    ("operon-statistics", "1.2.0", "statistics.var_test"): (
        "70bd5f094760425770b43ad5b038c6f3abd7a0fa5f58c2dcfcb93398540793ef",
        "e7dd178ff28d3042016cdda7d8835a1b10b6cb3083374716437f5a89a3037fbf",
    ),
    ("operon-statistics", "1.2.0", "statistics.welch_anova"): (
        "12e075300798eac353c556ef9219372ff44a5ddf853e0d614e098158a173931f",
        "57bdb32ef7a07707db6992cafe78bc99afc798e3c41bafdfd1a2473ceef6e625",
    ),
    ("operon-statistics", "1.1.0", "statistics.bh_adjust"): (
        "aa5369d885f22a056a8a6944737beccc6cf6621946eb99fdd0fdd9c933dcc49b",
        "d7e89dfa5affb82f0ec30de76e55535420ea7229d6ae48528e0f25de06e98428",
    ),
    ("operon-statistics", "1.1.0", "statistics.bonferroni"): (
        "a8d90599620617ebaec25ff9a725b895263bfef8b9c1facf5426035b82bf9f35",
        "72e2420ea5ed54b5e2777e06e8a6338073f119b7daf4d7d34c4a119281dcfe5d",
    ),
    ("operon-statistics", "1.1.0", "statistics.by_adjust"): (
        "5e79cb4d6b2a776e0277d09493976c50fd2ea812ca9c70497a2b185061926009",
        "1de3ec0b9930d136e585e56ed7d2761cb83ecf0dc8a6696759a9208dc1a20001",
    ),
    ("operon-statistics", "1.1.0", "statistics.fisher_exact"): (
        "3601fe4084679993d8c6c945a5481029ca99fe6837a6da0a818e958c3f71c565",
        "349d555c614ed437674e8cf804e6ae93cd90245180fd4d7d90df722b146b349b",
    ),
    ("operon-statistics", "1.1.0", "statistics.holm_adjust"): (
        "a544906788110292fa0df06a4e50bdd5c610d68f2b65c11d0155c3eb818afbc1",
        "104ff26b3d2dce0b5d7ddf9daa676db235c7deaad6fe866932dbf9239fb63d29",
    ),
    ("operon-statistics", "1.1.0", "statistics.mcnemar"): (
        "92ef61cc8b3ab75501d0b68860dc50699c9641e43fe1aff3871e1a27ea8049d6",
        "d851ccdfbcda0c98d852b90c8d7778fa018868b7bf581f011d840fa53340ab5c",
    ),
    ("operon-statistics", "1.1.0", "statistics.sign_test"): (
        "dcbec73885890a9c274b175aaaa407f6449e61bca08d3bad8097d98a6605ef0a",
        "6925b6839d34a77b65eb8fe837c0f2e186a19430fc5831dc638354c5cf3f759c",
    ),
    ("operon-statistics", "1.0.0", "statistics.bh_adjust"): (
        "54340f3456aa5c6d1af20cdecf3e6895b22ee91fe0dc2abaf3ee1668cd2584e9",
        "d7e89dfa5affb82f0ec30de76e55535420ea7229d6ae48528e0f25de06e98428",
    ),
    ("operon-statistics", "1.0.0", "statistics.bonferroni"): (
        "6ad78ce9defd56b87eaddc1bfa2ed59b540467623c892a4ef7010caebc11ec98",
        "72e2420ea5ed54b5e2777e06e8a6338073f119b7daf4d7d34c4a119281dcfe5d",
    ),
    ("operon-statistics", "1.0.0", "statistics.by_adjust"): (
        "c18f6aa624379df1c0fdf53e54a32cb6c2473552aa7bf2099afb0eda55bf32ea",
        "1de3ec0b9930d136e585e56ed7d2761cb83ecf0dc8a6696759a9208dc1a20001",
    ),
    ("operon-statistics", "1.0.0", "statistics.holm_adjust"): (
        "d46a55535dce4526a9aca27e63505d57d0533aafe6f4f09a0bc475c31e343bcc",
        "104ff26b3d2dce0b5d7ddf9daa676db235c7deaad6fe866932dbf9239fb63d29",
    ),
    ("operon-matrix", "1.2.0", "matrix.cpm"): (
        "beb93afa57ad90099c8c0099e4d080dbaa2dc968bd21d5339a2f47be47e680ad",
        "b89a7ebe25137266268f86375938620f83d1cd1b771c8b7281922fe6eac04b6e",
    ),
    ("operon-matrix", "1.2.0", "matrix.read_mtx"): (
        "9f62cbdf676d9d92f5d67fb467ef4e3ad5eb409d50985ca398b2c448ecf01b7c",
        "0ea7486e6fb96e840338da8359304a2355ced52ce7c8089ee77007d93e99a874",
    ),
    ("operon-matrix", "1.2.0", "matrix.score_difference"): (
        "ea86b3f3261baa0bbec3dff8da1ab09327a8705f4f2abe450822410a4e776735",
        "e01b309f9b6d83d214ff7af8696b758b4d182cf4bb5c517ca6514e4cf976c659",
    ),
    ("operon-matrix", "1.2.0", "matrix.select"): (
        "b24e5925347ef79df1ac1f105a348b463bd1f008dcc92e5e53a7c6ca42685b86",
        "e685fda5f26396810fa338f4d3ae1987fd4213410197ae6e9fb6673de92eaf01",
    ),
    ("operon-matrix", "1.2.0", "matrix.to_mtx"): (
        "8d99b411b4e5ea6245191eae9865955a3093e7ee75538eb677be7ccfe99157be",
        "06fd99be23d808082aca5b0865bd602babdd9bb0782c55e026a2382c860f340b",
    ),
    ("operon-matrix", "1.1.0", "matrix.cpm"): (
        "ec3d38802abfff6d1c50e08878efeb05891d0526768a348b606630a9fcb5e76b",
        "b89a7ebe25137266268f86375938620f83d1cd1b771c8b7281922fe6eac04b6e",
    ),
    ("operon-matrix", "1.1.0", "matrix.score_difference"): (
        "e78f04834302f5dd10e8fb1604a9e604f6628b43e88871bd346dbe23dd5e6362",
        "e01b309f9b6d83d214ff7af8696b758b4d182cf4bb5c517ca6514e4cf976c659",
    ),
    ("operon-matrix", "1.1.0", "matrix.select"): (
        "65bd7b89cc952a897d7f750d17a497c83efb4fc08b9ff62486c64f4730880e09",
        "e685fda5f26396810fa338f4d3ae1987fd4213410197ae6e9fb6673de92eaf01",
    ),
    ("operon-matrix", "1.0.0", "matrix.score_difference"): (
        "ffd154c21e1ff8e48158ddb5ccccff0399f8cebd214c41a15b3b23c5760b48ee",
        "e01b309f9b6d83d214ff7af8696b758b4d182cf4bb5c517ca6514e4cf976c659",
    ),
    ("operon-matrix", "1.0.0", "matrix.select"): (
        "4b486c8bd4eea985727651d7ef0c2e2354169b9b408efa6131432d7732b438c5",
        "e685fda5f26396810fa338f4d3ae1987fd4213410197ae6e9fb6673de92eaf01",
    ),
    ("operon-seed", "2.6.0", "operon-seed.describe"): (
        "f95c2f55727c9d0802f8e38c9027f0e19b9806da0a20718e7aa3ddc735f4b5f6",
        "eb237bada4f97b2f5d55820a49a127e7669ddb4e8db810a6837042bb7e60cff5",
    ),
    ("operon-seed", "2.6.0", "operon-seed.impute"): (
        "dc1ae84a04dba76e18dbe6aeb0cb27c3fb1b25a11bf13054926f4caa1a7ffe46",
        "aedf24a95311b9fb5670039037e099b030a8960515d9404a82804d61eb83fe05",
    ),
    ("operon-seed", "2.6.0", "operon-seed.log_transform"): (
        "dd9ef9d8ddd977a32c0a2b3060338789ec8e261fa7fa79a427b2e7195f217f27",
        "2aa32e8d2c0003e9cfa02d5f0ccadd3582e255481590dc70a5fb9cd1e4745921",
    ),
    ("operon-seed", "2.6.0", "operon-seed.min_max_scale"): (
        "1eb329f13ed2de90b9b6e0e1992cb739d77bad194ad36368a20f86e22807dc1e",
        "9e87169922c06d6423ceb7aea3fb127cd97e2374b7ed1956b2fb4629957726c4",
    ),
    ("operon-seed", "2.6.0", "operon-seed.missing"): (
        "204c527cafcc8e9d002a9ea52838822e907591f44302d61d79aad36d0269ecf2",
        "71e5e990a1c4d882d1ba65550c98bf34e6164cd8f321ddbd19a41690699c996a",
    ),
    ("operon-seed", "2.6.0", "operon-seed.rank_transform"): (
        "c4df1847cff85f32ffc320616f6bd09d31201887c658e139d64ae51d14e057f0",
        "eecc5a4b1a86be428b537b6087409bede6cab98476504457a8bdcd922d0ebf3f",
    ),
    ("operon-seed", "2.6.0", "operon-seed.read_table"): (
        "870d00ed042e3cdc969a7d3f1a05e19e25591d6b6e0c6dc8c314ae827d699f9b",
        "8fa7f3103855179cd266c799dcdb33932bbe452d032f3a45271393a42a2a4660",
    ),
    ("operon-seed", "2.6.0", "operon-seed.robust_scale"): (
        "a6589201a58fd3761834cecfdcb868d9ef00f5784da52fa5d175c0218ab1ab7f",
        "feea35dc5bfbf51f7038156b6f3ea34ded65b6eb5825ae48c351091173856a5a",
    ),
    ("operon-seed", "2.6.0", "operon-seed.scale_features"): (
        "758201377e053861f1671f605cbb24ac0dc6893704f8d557ad195af7e4faa797",
        "5ae45c28378b288a3b7ea055d78764b207bf7a8009ff0f49b7064b3cd350734f",
    ),
    ("operon-seed", "2.6.0", "operon-seed.softmax"): (
        "62757b5971ada39bc552f58d83f38295f93a73f6a327e3c0cd838666f898fb20",
        "4a40ac28c728bc1c370320c2921e2b01be1b7b149ec64e32b94efc4898b59c73",
    ),
    ("operon-seed", "2.6.0", "operon-seed.to_csv"): (
        "5f7a4a947b033655d6fd0e58b0fa2a234ae29e96e3e1d7b45c62ad275bcee3b3",
        "509de3c5c42d9fe35c11eb16772086f5a314439425a9b6d6e6004796f4987e82",
    ),
    ("operon-seed", "2.6.0", "operon-seed.transpose"): (
        "b59694f388db5e45a16adc5d6043c2d4e3fb9359daf461f95fa54fcfeb5850f2",
        "de1923151c85125cb24e234c4ee564d47a7c5218872b806f887daddd40fcc9ba",
    ),
    ("operon-seed", "2.6.0", "operon-seed.winsorize"): (
        "d6ae347430f47d6b28d1a7c730a078198ec81a19f35f82388902a955303e50ed",
        "d47556644cf32e77cc1ff789b2007f90dca1ef01a4f190184da8bf93f6d61bce",
    ),
    ("operon-seed", "2.6.0", "operon-seed.zscore"): (
        "bf99bdf3015a806b1e32ea7924593ad0de174f3020dbdf91f88c3ddbf306f2a4",
        "a65e43ea957cd91076d4a46664b551a0c7fc154c9a97dc7e6990a87361fe7684",
    ),
    ("operon-spatial", "1.3.0", "spatial.agreement"): (
        "8cb8b4df79e417966e652a972a2ee033fd915d4fc218cbea4003e5373ef4f11d",
        "13b0311435b5d2cb97a28a9fa4429384095d6fce4e71bec1937363eab00309c5",
    ),
    ("operon-spatial", "1.3.0", "spatial.neighbors"): (
        "766a88b2598359c71cbfc37c5aae619a1e32c221abe45ecfbfece7f953b59cc7",
        "b9a1361866f71032fc86467aa8bee60e1efa3d393b101e420a6907018da11b88",
    ),
    ("operon-spatial", "1.3.0", "spatial.normalize"): (
        "9a58c423e7007fd3e4718c9cdd88a8238ce78902b1de78054a97ab52f94a69ba",
        "61f1b8f8d35dcabb3c419ea7515450a3b76b09c9c43e7064a5465286e00649e2",
    ),
    ("operon-spatial", "1.3.0", "spatial.partition"): (
        "f54e54104bac410e3b14809220d41b326ad2fa1ec81cccfd807ebb1f4997eb71",
        "cabd6a0c3b2b0ab57cefc20f92e25a13d9aa437f23e45609e1bc211a89500c7a",
    ),
    ("operon-spatial", "1.3.0", "spatial.read_reference"): (
        "929603834faa914b350270379c9ef52f8c90b1327aeedd3d76e5b2ffdf32b2da",
        "0800ec83586424d4464cbe769999477e3011f18b5054eae571490c5383f09ba7",
    ),
    ("operon-spatial", "1.3.0", "spatial.smooth"): (
        "8ce4227ca1027f54a3d13a99d54f5493540233c11abfa7d25318a0fa801b281a",
        "50cdf9ce2bb45cfa6a8b0766d5e93e88e2022054dc671c7caec502f456621688",
    ),
    ("tables", "1.3.0", "chart.bar"): (
        "98c00c1fd60e097a2c09546098f493b526ae7014c218f54688d2c6ecfb374306",
        "de4469e7370c7c1d5cb53202da9a17ebbd1f76146c1f525ea1725f43fd08ce51",
    ),
    ("tables", "1.3.0", "report.summary"): (
        "4dbca9e4e016a174413ea9e3d69360149fdc9b6fbd83fcfaec166015f4cdf229",
        "dda8a466e2f58643e508835e3a17fba067bb9ea1a9fc63a48275c9b265896128",
    ),
    ("tables", "1.3.0", "table.group"): (
        "79c9820160e4a209b27e913b093d80ddeba37d9ecef27ad25dd44b6dfa128019",
        "7cf4715d465474eba6fed4eeacfab1ab707fc95ae5f6ab68605cc19664ccc5ce",
    ),
    ("tables", "1.3.0", "table.m49_region"): (
        "d5938ed97bbddd80c2cc21db706cea31488488e043e4723a26d43f57866572e4",
        "b0552e1c544ff4cbdbb42979e1f399ec121a289f660de922eec8de34bc838a60",
    ),
    ("operon-seed", "2.5.0", "operon-seed.describe"): (
        "cc75e59bba375a9408e373140fd91579ffe50cbc99163614cad32b4d231fffb9",
        "eb237bada4f97b2f5d55820a49a127e7669ddb4e8db810a6837042bb7e60cff5",
    ),
    ("operon-seed", "2.5.0", "operon-seed.impute"): (
        "7d6056319654a95df9eaf38809ae65a02cbcb2fefdad96eaa582a64c348fc98b",
        "aedf24a95311b9fb5670039037e099b030a8960515d9404a82804d61eb83fe05",
    ),
    ("operon-seed", "2.5.0", "operon-seed.log_transform"): (
        "11ed92f780244af875861fc6d6660f832e461ce7ff552c3d87f32df6fdadbf1f",
        "2aa32e8d2c0003e9cfa02d5f0ccadd3582e255481590dc70a5fb9cd1e4745921",
    ),
    ("operon-seed", "2.5.0", "operon-seed.min_max_scale"): (
        "7159337cc48101a81798c6253dc59314f31eb1cfeb3d175261a5f5f8cd3100b0",
        "9e87169922c06d6423ceb7aea3fb127cd97e2374b7ed1956b2fb4629957726c4",
    ),
    ("operon-seed", "2.5.0", "operon-seed.missing"): (
        "fd905e399719e1f1181b511d46ad7eba39454a8dcc715e71d35b1f3e12a99b27",
        "71e5e990a1c4d882d1ba65550c98bf34e6164cd8f321ddbd19a41690699c996a",
    ),
    ("operon-seed", "2.5.0", "operon-seed.rank_transform"): (
        "61c8c30383f0e0b974f66fd7882aeb96670390c6818707135fd5212b19068a17",
        "eecc5a4b1a86be428b537b6087409bede6cab98476504457a8bdcd922d0ebf3f",
    ),
    ("operon-seed", "2.5.0", "operon-seed.read_table"): (
        "c927b27d88ad3b7793a7c0ad11234f4c865ff813cd76af4b9409c4875e8744dd",
        "8fa7f3103855179cd266c799dcdb33932bbe452d032f3a45271393a42a2a4660",
    ),
    ("operon-seed", "2.5.0", "operon-seed.robust_scale"): (
        "fbcdd6f368001f9dbfacd9654653268c4e842b84d9d394ad65d42777165cbd4a",
        "feea35dc5bfbf51f7038156b6f3ea34ded65b6eb5825ae48c351091173856a5a",
    ),
    ("operon-seed", "2.5.0", "operon-seed.scale_features"): (
        "eb9d1ba8a0305e8dfc4975026f7893ce35f15fbb6f4f44b16a30826e03a56ebf",
        "5ae45c28378b288a3b7ea055d78764b207bf7a8009ff0f49b7064b3cd350734f",
    ),
    ("operon-seed", "2.5.0", "operon-seed.softmax"): (
        "963375e6bcd61fb67b3f147c7bf8a6f3845e1ff05be27c837fc98064b9be9140",
        "4a40ac28c728bc1c370320c2921e2b01be1b7b149ec64e32b94efc4898b59c73",
    ),
    ("operon-seed", "2.5.0", "operon-seed.to_csv"): (
        "a416a5c08e55ac4ca3f853e7d349ae91bf832eb4632228ed10aca4fa47fae535",
        "509de3c5c42d9fe35c11eb16772086f5a314439425a9b6d6e6004796f4987e82",
    ),
    ("operon-seed", "2.5.0", "operon-seed.transpose"): (
        "73100cf02e918188e01abd5d9547f02ee4f0de328506a716237245ec7b56d305",
        "de1923151c85125cb24e234c4ee564d47a7c5218872b806f887daddd40fcc9ba",
    ),
    ("operon-seed", "2.5.0", "operon-seed.winsorize"): (
        "e803af02245965278e17191b49848483bab0caca08fd40f7f3bbf496ffa2aeab",
        "d47556644cf32e77cc1ff789b2007f90dca1ef01a4f190184da8bf93f6d61bce",
    ),
    ("operon-seed", "2.5.0", "operon-seed.zscore"): (
        "d7552c151bcfe295c7e857fa79b667e767bbcd1174b84db23feee829bea9a685",
        "a65e43ea957cd91076d4a46664b551a0c7fc154c9a97dc7e6990a87361fe7684",
    ),
    ("operon-spatial", "1.2.0", "spatial.agreement"): (
        "446cc6286ca94ff8e62301f27b1dba3732dc7183e925954081521e19c35e96e1",
        "13b0311435b5d2cb97a28a9fa4429384095d6fce4e71bec1937363eab00309c5",
    ),
    ("operon-spatial", "1.2.0", "spatial.neighbors"): (
        "ce4fb8cc7f72bc068d20186ab3cfe651730cfe03932c04bba53ab4baae0cf508",
        "b9a1361866f71032fc86467aa8bee60e1efa3d393b101e420a6907018da11b88",
    ),
    ("operon-spatial", "1.2.0", "spatial.normalize"): (
        "bc451893357cc72b3f403d9bf7fe54902c74f4cd64de5fcb0d380bf3488570e8",
        "61f1b8f8d35dcabb3c419ea7515450a3b76b09c9c43e7064a5465286e00649e2",
    ),
    ("operon-spatial", "1.2.0", "spatial.partition"): (
        "943492c58eb9fade495677731c349d17dcc9f1f14c75a3c2a82b89bca6e0f427",
        "cabd6a0c3b2b0ab57cefc20f92e25a13d9aa437f23e45609e1bc211a89500c7a",
    ),
    ("operon-spatial", "1.2.0", "spatial.read_reference"): (
        "4d50b7d085b22f7e919bfcd1f9a155e90b96f7b0ac76a942d990a01564ea5eae",
        "0800ec83586424d4464cbe769999477e3011f18b5054eae571490c5383f09ba7",
    ),
    ("operon-spatial", "1.2.0", "spatial.smooth"): (
        "f4c00574df2c01132b41b6b2cc05f09ed17ad043c4d405b94343be5f7eb8aec6",
        "50cdf9ce2bb45cfa6a8b0766d5e93e88e2022054dc671c7caec502f456621688",
    ),
    ("tables", "1.2.0", "chart.bar"): (
        "7d1e61b616b8cb2ca6cb362d944a4e8bda20a037853a33a11ee485b7dcae28c5",
        "de4469e7370c7c1d5cb53202da9a17ebbd1f76146c1f525ea1725f43fd08ce51",
    ),
    ("tables", "1.2.0", "report.summary"): (
        "efe4b71ae8c59f4a4c5667a72ba7b50f16036a44beef8503ab01efd5590c6d98",
        "dda8a466e2f58643e508835e3a17fba067bb9ea1a9fc63a48275c9b265896128",
    ),
    ("tables", "1.2.0", "table.group"): (
        "c0b6db21126582a9c2fd260911a847bcbba8ec161d6f7b51036e83ec5c5eb086",
        "7cf4715d465474eba6fed4eeacfab1ab707fc95ae5f6ab68605cc19664ccc5ce",
    ),
    ("tables", "1.2.0", "table.m49_region"): (
        "298ccf1a2dc6d56d403963c04ccad06a56d1e6d2bc48e3e5f01a41daa758fd50",
        "b0552e1c544ff4cbdbb42979e1f399ec121a289f660de922eec8de34bc838a60",
    ),
    # Renamed libraries retain the exact reviewed sources and comparisons (docs/protocol/operator.md).
    ("operonai-agreement", "1.0.0", "agreement.bhapkar_test"): (
        "cf89e1fb15d26a613df9a28842d28af2eb07210b749bc9b7f6d2e25de67dd917",
        "cd58481c60ef9ff9957112b24bdf9aa2239a4c3100d12d2a8d34d4397a277973",
    ),
    ("operonai-agreement", "1.0.0", "agreement.cochran_q"): (
        "984bbfce3e9f13e59c7d37b0c517b09a59b77d1e6b52070bc4e0cca0fbd9a744",
        "fb7279441e78df64201ea7faefeea7db490fc217ffae7bd713b046b2c58579a5",
    ),
    ("operonai-agreement", "1.0.0", "agreement.cohens_kappa"): (
        "321e2ee74d88fa5e3048e5d18dfe1384f2aaf68a87609730dead7463acf2ce8b",
        "60d2616ed0a42f6c734b15d29563d6003132204677affad8b938a1e22399b340",
    ),
    ("operonai-agreement", "1.0.0", "agreement.fleiss_kappa"): (
        "14967f9d47eb2d6653e859c1cc615a48684ac779ca6b42f7459c8dfde73b7786",
        "ebd845e3779082acfb9448cb3f279a786937a25f4557521b2fded19088dc64a8",
    ),
    ("operonai-agreement", "1.0.0", "agreement.stuart_maxwell_test"): (
        "6b0093eb6c342fc824b8ce165a95f2bcacd0e75024d49ed99a27a6658679b836",
        "3cca80679ecf5c9b88009e9114f83288e4eedd2684ac624d0939660f3ea9d19d",
    ),
    ("operonai-alignment", "1.0.0", "alignment.join"): (
        "c14d28b21b8dc3cd210578c0e0e0c841c99b0657f4e119d3a7c16b41cbe96fbc",
        "5dc3cc0ac06678041d9961f1620cdb5c0c67c567c22bb1939c8fb7f1b9a3eb93",
    ),
    ("operonai-annotation", "1.0.0", "annotation.expand"): (
        "a6ea425893cf7b546093a4b449af716152d5ee419117b2aad3367fab9ff81143",
        "62b015c2c096718db459453fab0be2eaebad91ef301f179de5a7cc8a4550d83d",
    ),
    ("operonai-association", "1.0.1", "association.cramer_v"): (
        "f69073896103a95166901d953d78840ebcacceed3c74958c9caf3b0ae6197f1d",
        "9724e95bd755bceb9b6735715856214a184880a9f05168024472666c28d2a76d",
    ),
    ("operonai-association", "1.0.1", "association.kendall_tau_b"): (
        "b78cd7a401fe9f47797206c67dc99ab5095e9a18d4f73bbd89064d874d1e7512",
        "5678461ba497953e0a186d680aed0feafcd9a490e656eb9887376d13494fc5d9",
    ),
    ("operonai-association", "1.0.1", "association.pearson_contingency"): (
        "047921e8a7045a01517deba5d76802d87e9d19a2e55ce3e4f7c40fc2a63b6a29",
        "0b3c20c5db8ebb87522122ae46ad3ce61a8e39c6cce151c42280e7134330bee5",
    ),
    ("operonai-association", "1.0.1", "association.somers_d"): (
        "5198cdad6bf92a94bc96e24cd5b8ca7146ed0038a4b68bc9f5e688db342137d8",
        "5a9b8fea7f6c55903c649bbdf5f97845dbceef1751582665432195b4d367700a",
    ),
    ("operonai-association", "1.0.1", "association.tschuprow_t"): (
        "0165ad59fb0ff7313ca65b5e40293c2cdad8fda8d5955f5a52d29ebf716dedbd",
        "8157032a90797a55ecc641f913923abace11939a8e8dadcc4f8502165b6236ed",
    ),
    ("operonai-binomial", "1.0.0", "binomial.interval"): (
        "8768b3b072d10f924ac7cd11e4c7564ce2fcb7cb781dedf790f9d0fed5a0ca30",
        "b68388d09deb99b676f3da146cc8c448a5ae638ef1dae6d4baecd2a2810ef231",
    ),
    ("operonai-bivariate", "1.0.0", "bivariate.kendall"): (
        "57e63482c1d221f470b592ebfe7baf7181c14187dff4655e1b34fd47abd0cee2",
        "c237db60351cc399903436b207d2ed459a8b2bf519755364b657cd089b47816b",
    ),
    ("operonai-bivariate", "1.0.0", "bivariate.ols"): (
        "b2c9223a2dd978abdd3e711c2fb99a19992e28f9d9fcabbc3567bbcdc77130b1",
        "fcb29702d3bc4608adb6dd219348c88958c10eb3be281f637eec7f9627db4a5f",
    ),
    ("operonai-bivariate", "1.0.0", "bivariate.pearson_r"): (
        "67ac2de9334e33189e410ebae22d60c6263648cacf5193f4e22c9631bdae1b9b",
        "253f6b0c113991cd830f8a5c714a3f54ea2967cdc5e3569018d88f0541d0d805",
    ),
    ("operonai-bivariate", "1.0.0", "bivariate.siegel"): (
        "eda0321a7de30488b926392c4447864b86958212c49a96e28ea1a02e7f4f44de",
        "ba0067abde9d8b483342715fa61fa2aa546c26d2948b85dd0dc8cb7d13174e16",
    ),
    ("operonai-bivariate", "1.0.0", "bivariate.spearman_rho"): (
        "3cbd54b2423ae0f7da9e913e12bd22fdf1b2fb3c6ec69155452266c4dacf4738",
        "7f839f81c605a2ce35e38ede194638677c87a9de8eab95cce31e11b0249c06a1",
    ),
    ("operonai-bivariate", "1.0.0", "bivariate.theil_sen"): (
        "0bfa6aa0a5dc7295fbe0bcd488d28968d4638ad50325b51ac1255e62cf005f3f",
        "fc387744b9741607d5c49d315fac3e8d95dd5721a8cc068d1fb8bbc07eca875b",
    ),
    ("operonai-calibration", "1.0.0", "calibration.calibration_curve"): (
        "abd1eb7a664f7afcc4a0f522598297628190c97813b4914667f5aaee351ec0b2",
        "7494ed8a2bc1b591ed4139daa8a9c6436b596206650270c8ffdb0a9949ad4246",
    ),
    ("operonai-calibration", "1.0.0", "calibration.calibration_slope"): (
        "59af52bc95bc1464d53191193f8d19f5eb3437cb382ccd8b688558b29ae32698",
        "3df5ac48255d96e53c898dd001bae8e839d25eea9fc1fd961cddaf447a754740",
    ),
    ("operonai-calibration", "1.0.0", "calibration.hosmer_lemeshow"): (
        "014a64c90640800e75e745d6d81c2b22228ad5df9e3dfcfc0071c23558c85e34",
        "225bb5ac9189f0ad74962b1ca970ca16a29022b4fb972bf900c5f8f4d9f80000",
    ),
    ("operonai-classification", "1.0.2", "classification.classification_metrics"): (
        "983a39c3aaa161c338d9ad047498ec28b6c7c8d7828dfb310d53672792c24aab",
        "9b3804c51b92e2453625e84a81f68d9a3f79abb16309b5e229d1c94f54cfa331",
    ),
    ("operonai-classification", "1.0.2", "classification.decision_curve"): (
        "f801201c40abba55600861de5790382a505d2b91448a0f5e88be7497511669f4",
        "a983b46b32ecf0a87f040d98957b87b88b80920f4af4fc25c4ea7839f7283c42",
    ),
    ("operonai-classification", "1.0.2", "classification.delong_auc"): (
        "f8f86f2d451f54cb8562b846b447395371128c69b042ef5dbbd2a6580b25a196",
        "f5b5ddf0360dd231c78aa03e0a3b5d34dc8e8324bbf54c9520006031e28cd843",
    ),
    ("operonai-classification", "1.0.2", "classification.precision_recall_curve"): (
        "72e8cdd9e548a6c9c68118452374fffe79d420827bceb4dc6e01042b77a8ed82",
        "c3ed9afba791596a5da07c749a9a94b85779eda38fcbe127484946c141ca224f",
    ),
    ("operonai-classification", "1.0.2", "classification.roc_comparison"): (
        "6f084a86b0ceb4fb0648bf1297389a339c668d7480bcbd76855d9fb6a97934cf",
        "fcbd4fef04d5a04c86135c24f025cd187062900589f40f3729df5698831f18f3",
    ),
    ("operonai-classification", "1.0.2", "classification.roc_curve"): (
        "b679fd3800786bc45f312deb318d13182210ea3466449b99280b902ce8f4b679",
        "e807d8520ceec1568820740b9b6e11556c471abae294727860ab482bf4d98b11",
    ),
    ("operonai-classification", "1.0.2", "classification.youden_index"): (
        "da57b446f566170a46a3a6512c820ceb4839564840f07f977b330316a92a05c0",
        "17c8281bae232fae787112073b774b08eeb8299e53be7d7c3d0ae0769bec5a4f",
    ),
    ("operonai-diagnostics", "1.0.0", "diagnostics.breusch_godfrey"): (
        "6ee928f9db004301de6f305c22a9113de3233a2a8456d45dfd5324ef5d9a766a",
        "91abad03ea7c2f3624bfdd76db7b62d61ac75f469e28fa3ffeae0ac33e75161b",
    ),
    ("operonai-diagnostics", "1.0.0", "diagnostics.breusch_pagan"): (
        "c15ebcdcb04f6f35abbf234a337d94dd6e783098e4240f34736877f619bfbadb",
        "b5ebec759a1bf2bd7d7652c0d380144613c4c93e9231a01249f9210fe93676e6",
    ),
    ("operonai-diagnostics", "1.0.0", "diagnostics.reset_test"): (
        "1bd5ec2dabcf8eb71768793dce05ef7150126ccd4feb66aab3401877e41e5ac4",
        "d1759bbda9798224786ae2e6fdb28f7dd4245db73018e4b77a9a834bc1b3769d",
    ),
    ("operonai-diagnostics", "1.0.0", "diagnostics.white_test"): (
        "e4ba2381784c98837c938bd88ce237f2789e6fd65b28994eae5db244c8ad7c2e",
        "2a1eb0e0c79313f03b6abcbf4516b36968a76d4cba63275137abf6524d66fb2d",
    ),
    ("operonai-forecast", "1.0.0", "forecast.binary_set"): (
        "7d4c02680ef38bc83a5e64865d7260aa3b186235c7b8c4fc561986812534cf44",
        "5ec03c041c498de499ce25b588a71a713dd3311f7e585eba3f245d3bd80abb83",
    ),
    ("operonai-forecast", "1.0.0", "forecast.changepoints"): (
        "9bf1c7a0d5326939d0cdfaebab2d95d4292b704b0306b931323f5b1ea6b70545",
        "cc08f62d97345990cf0c10be773b3c67ec5cf2bd625a1fcdf5756631294bfec8",
    ),
    ("operonai-forecast", "1.0.0", "forecast.interval"): (
        "abd174ca43476825a97ce98ba8fd97c1ceca2d1531d9ec0c7cb7496888c27f30",
        "9d78fdc4c97304f052dc6e5856347876b9dbc6ffabf48086c7bb016a4427771c",
    ),
    ("operonai-forecast", "1.0.0", "forecast.local_level"): (
        "f5050a25b86d75598eaa475e9c8628e301958cae6febebf47824383d8ad420ce",
        "b6df96082bdc9dac2d8c9a5a11294d0ba370007a29008b0035c4ce052ab67a37",
    ),
    ("operonai-forecast", "1.0.0", "forecast.viterbi"): (
        "4a667f05c66d1dabbb60e587259824456811e06de9f219f68e15907afb8d411b",
        "4034105bb529bb7548f70ddc3c2b3ed35b008a7d135d8a336385e12516268f9f",
    ),
    ("operonai-glm", "1.0.0", "glm.gamma"): (
        "4f0e1356b2267f79ded6d89a4d30b48d9fbdf3671a388ff9dbf405523934b52d",
        "67c81b9cce730446d0380339f41f0876762955b3c9a54c32b8a7aa4b81810099",
    ),
    ("operonai-glm", "1.0.0", "glm.inverse_gaussian"): (
        "18db597e7067b031e5a671993b5750997660b7f41b42b97b0184d8bd0217b157",
        "52feff2cf5e46def0483123f630508a3dd667e9fbc31a9248f1946caf2f2a230",
    ),
    ("operonai-glm", "1.0.0", "glm.negative_binomial"): (
        "21b8a6e52d54f75a1cca949d9a8ba120a1ca9a98dded2aaea7dfef5c37aa360c",
        "a512ffea5b3073a5c25c3db9ce7d6de658442a30a7fa246709cf20ebcf678344",
    ),
    ("operonai-glm", "1.0.0", "glm.poisson"): (
        "f8b227cde7e9e09ecce77de1899849c39e6556d7b272b7cfe818d57df88e33f5",
        "3e24fb838a1e3ac4300af3efcd7f0d3daa705e6e0d3bb9c85dd175e2de0b695a",
    ),
    ("operonai-grayscale", "1.0.0", "grayscale.otsu_mask"): (
        "141e7810da561166d9417e47fd8b7b961464c28b212d7a3f84bac9e8f0060c09",
        "f28450753bd38bc9a7ce8aafa3583386ff310011e90f3fffe99693542082743f",
    ),
    ("operonai-influence", "1.0.1", "influence.cooks_distance"): (
        "af299aa246e19eff830900998a3f573216a42c3aea50ee6e4d3af3dd1277be2c",
        "984b19c3dc9525bd9f6bf247e687257a1680d295a3399d72717b16d963fd21aa",
    ),
    ("operonai-influence", "1.0.1", "influence.covratio"): (
        "81f36d886f7b8c449b7edfe48e78b0698e95c1e545aba037918729a957abc6d5",
        "0ee05f20e39de045e89ac7bf237970e7bf1494186de97ab92d5eb1c904ec1b27",
    ),
    ("operonai-influence", "1.0.1", "influence.dfbetas"): (
        "62e467b663a505672f418091f6b6086ccc690ef45e9007e05d5801ef4bd7420e",
        "de46b4f6b96e0f5dbbc7b5d4946290f90f0e6500b728685d1f09be5b88f3c716",
    ),
    ("operonai-influence", "1.0.1", "influence.dffits"): (
        "7e6a137ea534f40de393d626769f88b83a7aa5e0589d27cba7fe2a01302599b9",
        "cf077905064a1c732b364173c1f089d8fde41e13896299283a15f95d1b81cef9",
    ),
    ("operonai-influence", "1.0.1", "influence.leverage"): (
        "c67f74c56df26f487e034cbb2068087bb4683c68dcbf297ac30ea26c67caecb1",
        "258e477dc0ba32e60383c85856f304dc775b270e4ba61af06e687f3231015554",
    ),
    ("operonai-influence", "1.0.1", "influence.press"): (
        "4a232590436c229cf6e21e7fba73d4dc044f54d423ccd7ba64f7c53f470f5cc5",
        "933f95711c7157766b5fa41c29ef3a45fec6193885d82837f2f00d39bb3b6d7a",
    ),
    ("operonai-influence", "1.0.1", "influence.standardized_residuals"): (
        "f0f4257c18923ac0dfa2355d388d219045a1605a211a41b00e50c6f00a743751",
        "5741367af927956b7c11f15623614df25295e63680b7bd5e25831d98f01588d8",
    ),
    ("operonai-influence", "1.0.1", "influence.studentized_residuals"): (
        "f3ac7cc0e2a0a7b7abbc22b2f94bd26dd4d6b3dec996b8dd6772332625679263",
        "f001db5758fc9ec76545a8ad1dcbdeb5b68b210a927d8cca6e843097f75ddd36",
    ),
    ("operonai-matrix", "1.3.1", "matrix.cpm"): (
        "5e7c7155aad4a32ed23bc6abf03749e1531563a6f49935de4f2a206f66ea86e1",
        "b89a7ebe25137266268f86375938620f83d1cd1b771c8b7281922fe6eac04b6e",
    ),
    ("operonai-matrix", "1.3.1", "matrix.read_mtx"): (
        "c2ed058d21a573af38ac6497f816db971c13c15d27cb9475932031806ca683b6",
        "0ea7486e6fb96e840338da8359304a2355ced52ce7c8089ee77007d93e99a874",
    ),
    ("operonai-matrix", "1.3.1", "matrix.score_difference"): (
        "e63b74f6307cfcd4e6e7ef641a1a209024caedbac3156543a2ef2fca0c7c503f",
        "e01b309f9b6d83d214ff7af8696b758b4d182cf4bb5c517ca6514e4cf976c659",
    ),
    ("operonai-matrix", "1.3.1", "matrix.select"): (
        "cb43220653faab3c0f0c9ed654ceeb6af778ea752286b714dc9e98e312911a9d",
        "e685fda5f26396810fa338f4d3ae1987fd4213410197ae6e9fb6673de92eaf01",
    ),
    ("operonai-matrix", "1.3.1", "matrix.to_mtx"): (
        "6f24f59cf63069a3d81920e51b217e1bb084d64557daaa05203b098b191e1064",
        "06fd99be23d808082aca5b0865bd602babdd9bb0782c55e026a2382c860f340b",
    ),
    ("operonai-partial", "1.0.0", "partial.pearson"): (
        "e3431be48080c9f2475c88fb5b986d55bfc5410a5b3df229ebec2a3683aa490e",
        "c85df25e420e585bba3776937365af44095ad049f924551363f5af44e3b8a0df",
    ),
    ("operonai-partition", "1.1.1", "partition.adjusted_rand_index"): (
        "9780de7195cdac5ac901b5590ac5760e75cae4678c3d72d4a3debe1edcb348c6",
        "82ec61c68ef23d67787a6eb2dd77ee1d42438c43d52ca3eaaee08913e47ff69c",
    ),
    ("operonai-partition", "1.1.1", "partition.fowlkes_mallows"): (
        "962e7a72b4bba243e20833234514fe9af330c67c0472d0b4791ca2b3c4362eac",
        "7af47a131689deb71f49eed95e77d262cdbedd79477e5d9afed810792ec5ea1f",
    ),
    ("operonai-partition", "1.1.1", "partition.homogeneity_completeness_v_measure"): (
        "2dfdca86259c820a7da4a553758ff168d0a89405220f16678e03f1f51c8bd966",
        "90b0015df3e658640bafd3dfe7c9b9907bbd1ae8f8b5ea1e25e6840e9da61d60",
    ),
    ("operonai-partition", "1.1.1", "partition.mutual_info_score"): (
        "a5b406e488b6d4445c70ff11ceb58bdcc7630f0a82a1975641098849e82d6625",
        "c38e17148fa23bee188a34cd676352826cb083923a48cf21958d358b052defc8",
    ),
    ("operonai-partition", "1.1.1", "partition.normalized_mutual_info"): (
        "a47cf3d1b1a859c7b9cd90e07018150c8d74a56cd02357f1d0793ef028d96af5",
        "56c19e413cfe660aac82eb55610e5c595f4a369db8555a7b014ee4d81bb6df43",
    ),
    ("operonai-partition", "1.1.1", "partition.pair_confusion_matrix"): (
        "7d9c15a7cb1c3b565e89eb9eb495acae23f21ebaa5e849f800e448e1fbbfe49e",
        "c1f4667ce3d16b30f8ac09aba53d530d3fac36008cde957af636d549035a2845",
    ),
    ("operonai-partition", "1.1.1", "partition.rand_index"): (
        "a8475683dbb6df2872b4d9b8dddaae4f3cb276c0beb89dd48d2b3c8c8c076d81",
        "7d20742f0aeb36c8216b573efc602eaa9de2a74adc55fe93baca1a3b9cc847f5",
    ),
    ("operonai-partition", "1.1.1", "partition.variation_of_information"): (
        "e7b7c233fc279d068bfba92d3910c5094f7d75690a9764ce48eb8888565ccec7",
        "b2753177b57a3fe41e77b95d5dfed65d5ec9beadf8025906f778be203813fc42",
    ),
    ("operonai-posthoc", "1.0.0", "posthoc.conover"): (
        "f2900b5faf52785429b0637646b261b976eea1794fbbc0aeb0395bef36589ab1",
        "b76404903a96b4d16fc97e023e665080a048829f459556d7c00f9336dfc4bcc0",
    ),
    ("operonai-posthoc", "1.0.0", "posthoc.dunn"): (
        "c0da116e9f9c5c7ff0f020ebc7414197a0668b821a89999e3ae41d9198fa3362",
        "a48a55f72b6fb92fb9af7f900e2ffb6fb54c8f3b4b8041aeb0aa17e3e4a4425c",
    ),
    ("operonai-probability", "1.0.0", "probability.correction"): (
        "07ee3f81ab93e78a6098458d8edfa67f2f4bbe4538a813c0cf71207cfa6920fe",
        "4a746f9c2e8b43c5f391517b59f7dc01bb3b6628985b417401fca1e467184759",
    ),
    ("operonai-probability", "1.0.0", "probability.fisher_combined"): (
        "2f84a0302faf18c2a2d63f625d8912fe4d08babc4497ccad43acd440b37f4920",
        "3a43aed141098e7b8d59f8f84879cf28a6595d584883422e99ce9776248f1b76",
    ),
    ("operonai-probability", "1.0.0", "probability.storey_qvalue"): (
        "1a6146e7c3b4416ba99dfa255b7705fd1194715a78e647b6780da7cce0726b0e",
        "f3dcf6fcb59da628affcfc3f32154fbd738de1848569fdf34464a0515ee8ac87",
    ),
    ("operonai-seed", "2.7.1", "operonai-seed.describe"): (
        "4c1e645befe9d644fd99de4ca4794975a7b270044c832d6648796cd9b223325d",
        "eb237bada4f97b2f5d55820a49a127e7669ddb4e8db810a6837042bb7e60cff5",
    ),
    ("operonai-seed", "2.7.1", "operonai-seed.impute"): (
        "7c61504595279bc2e50da527a122a6a4ab64940ff4d88279d44cac94cf4624a7",
        "aedf24a95311b9fb5670039037e099b030a8960515d9404a82804d61eb83fe05",
    ),
    ("operonai-seed", "2.7.1", "operonai-seed.log_transform"): (
        "a4a4a635bd0e17fcb05074221b9e7af929aeb6a92b680d851f5d209de665cafe",
        "2aa32e8d2c0003e9cfa02d5f0ccadd3582e255481590dc70a5fb9cd1e4745921",
    ),
    ("operonai-seed", "2.7.1", "operonai-seed.min_max_scale"): (
        "e35d89478509c77b71dc8f0e785ebdf0867396fa019a39fcc5a53cc5a97fea0b",
        "9e87169922c06d6423ceb7aea3fb127cd97e2374b7ed1956b2fb4629957726c4",
    ),
    ("operonai-seed", "2.7.1", "operonai-seed.missing"): (
        "155a8272c0f07cfe90dcd2d030273e72c712c4fbd81ca9964e1f1e80e2856a18",
        "71e5e990a1c4d882d1ba65550c98bf34e6164cd8f321ddbd19a41690699c996a",
    ),
    ("operonai-seed", "2.7.1", "operonai-seed.rank_transform"): (
        "d02d201b44e6f61da3bee33da0cf9dd9ac1cfcf6926df26a8089efa91b9afe63",
        "eecc5a4b1a86be428b537b6087409bede6cab98476504457a8bdcd922d0ebf3f",
    ),
    ("operonai-seed", "2.7.1", "operonai-seed.read_table"): (
        "0307aaada369e1852032ebbb9515c2109bdf6323d1f781ac749964481036132e",
        "8fa7f3103855179cd266c799dcdb33932bbe452d032f3a45271393a42a2a4660",
    ),
    ("operonai-seed", "2.7.1", "operonai-seed.robust_scale"): (
        "836437ea73cee5848cee21c9ad8aa1aeb42fcae1fd44841fe93b8108d7a6d263",
        "feea35dc5bfbf51f7038156b6f3ea34ded65b6eb5825ae48c351091173856a5a",
    ),
    ("operonai-seed", "2.7.1", "operonai-seed.scale_features"): (
        "8bd8e53b783067e9521bb68f00c42a898a3a442c7ce6703f99c0ec7857c0cadb",
        "5ae45c28378b288a3b7ea055d78764b207bf7a8009ff0f49b7064b3cd350734f",
    ),
    ("operonai-seed", "2.7.1", "operonai-seed.softmax"): (
        "0b5fe34d91da731ad47fdc5ef88b5df85f342e67b9f970c46d6e0b7337c98b70",
        "4a40ac28c728bc1c370320c2921e2b01be1b7b149ec64e32b94efc4898b59c73",
    ),
    ("operonai-seed", "2.7.1", "operonai-seed.to_csv"): (
        "d8c8b2d8cfde72d978143e5c608ed814bf592bdf996142d27dfefbf85b12d0ab",
        "509de3c5c42d9fe35c11eb16772086f5a314439425a9b6d6e6004796f4987e82",
    ),
    ("operonai-seed", "2.7.1", "operonai-seed.transpose"): (
        "184a9a5e11c6e1b2026ca592e548df875b1d43d7050d4f5a6764c33b78ea3f1d",
        "de1923151c85125cb24e234c4ee564d47a7c5218872b806f887daddd40fcc9ba",
    ),
    ("operonai-seed", "2.7.1", "operonai-seed.winsorize"): (
        "15bdd6f134ffe7bbcd24b0deb8c554cdd5663e9bfcb61027a0b644c506057263",
        "d47556644cf32e77cc1ff789b2007f90dca1ef01a4f190184da8bf93f6d61bce",
    ),
    ("operonai-seed", "2.7.1", "operonai-seed.zscore"): (
        "56a669fefb32d0918778db8cc471d5dc1076c8bb6adb08f6eb860d9580479b44",
        "a65e43ea957cd91076d4a46664b551a0c7fc154c9a97dc7e6990a87361fe7684",
    ),
    ("operonai-similarity", "1.0.0", "similarity.sample_matrix"): (
        "b47ba1eab2fa7e63ccca3694b380989aae0782ee01e02a080bc9338879d68ee0",
        "eaa39968f15b5e1e9d304522df1682fecde67b0e3c09773eea8a257b4aea6a28",
    ),
    ("operonai-spatial", "1.4.1", "spatial.agreement"): (
        "97bce078028178a6350ca02753c7bc32cc0e4a55d98e9c05652c9bbbc2218aee",
        "13b0311435b5d2cb97a28a9fa4429384095d6fce4e71bec1937363eab00309c5",
    ),
    ("operonai-spatial", "1.4.1", "spatial.neighbors"): (
        "1787f7c05eefddfa9d838422d8a2e9abf6c06f36e7d0e9d038b4994ce6af7855",
        "b9a1361866f71032fc86467aa8bee60e1efa3d393b101e420a6907018da11b88",
    ),
    ("operonai-spatial", "1.4.1", "spatial.normalize"): (
        "9c6e740f6f4749f338145624586e5b9e5c59c69871bc734170fcaaa39049dded",
        "61f1b8f8d35dcabb3c419ea7515450a3b76b09c9c43e7064a5465286e00649e2",
    ),
    ("operonai-spatial", "1.4.1", "spatial.partition"): (
        "462cd5b2a66fe59eadf5b314743eeba430d1b468c0e777d42f03bf4b4247c511",
        "cabd6a0c3b2b0ab57cefc20f92e25a13d9aa437f23e45609e1bc211a89500c7a",
    ),
    ("operonai-spatial", "1.4.1", "spatial.read_reference"): (
        "738b4efba2ca0796c71d8a454cb9edeeff5335988d46b5fd3554f00279b7771d",
        "0800ec83586424d4464cbe769999477e3011f18b5054eae571490c5383f09ba7",
    ),
    ("operonai-spatial", "1.4.1", "spatial.smooth"): (
        "69a9f392600090e60bce56a251ee68c2ffcfd1a985cc320a86c441a366d3474f",
        "50cdf9ce2bb45cfa6a8b0766d5e93e88e2022054dc671c7caec502f456621688",
    ),
    ("operonai-statistics", "1.5.1", "statistics.agostino_test"): (
        "e67bfaebfc8949f46ef65b425480f6e1c1b197895488573250b3f496c4aad754",
        "5847ca640191462674aa3f48279578c6f9b8b95f5d9c5beaaafba1baa4321ac1",
    ),
    ("operonai-statistics", "1.5.1", "statistics.anova"): (
        "65e55d3b26582d68290d066662179ce62204e41a2e2d58ff3056dd2dba15d6d6",
        "60b1e86c18eb2e4a331bcb132d2fc4c89c4385117b903e7fac3fd08ae6a23612",
    ),
    ("operonai-statistics", "1.5.1", "statistics.anscombe_test"): (
        "a87b3ae5b982ea235b8681372e7e99102c855a7913e65f99b1ee6fd46c3c3bf6",
        "cc5ac18b393f59fa7664e001c3f05bbd84b70fa0863e4d4619d02f746d12efe6",
    ),
    ("operonai-statistics", "1.5.1", "statistics.bartlett"): (
        "e932a13000ed154fc3f1d68900ab6626ccde4f7c643e5ccc796d4eaeaa54e92e",
        "19d3750c19f722f6e665678e01bd1fdc44690c7135e427f28caa5817de119f2b",
    ),
    ("operonai-statistics", "1.5.1", "statistics.bh_adjust"): (
        "fc6e774a3a2d19b0926e4879d1c088e39577b6113e69d9da4fd68aabe72c9c44",
        "d7e89dfa5affb82f0ec30de76e55535420ea7229d6ae48528e0f25de06e98428",
    ),
    ("operonai-statistics", "1.5.1", "statistics.bonferroni"): (
        "951fdba87b5958e969971f2fdbeb8ca7f13ab5e552f0931bdde3e192498a5301",
        "72e2420ea5ed54b5e2777e06e8a6338073f119b7daf4d7d34c4a119281dcfe5d",
    ),
    ("operonai-statistics", "1.5.1", "statistics.by_adjust"): (
        "36854f4ed29280cb06429165a79250fabf79f21a9bb20665598af10fa1784898",
        "1de3ec0b9930d136e585e56ed7d2761cb83ecf0dc8a6696759a9208dc1a20001",
    ),
    ("operonai-statistics", "1.5.1", "statistics.chi_square"): (
        "0b5058a91e1c7551eaaafa251c73e52aac36902fe612d12f470f4407678752ff",
        "c6c56d24ea7e9748593a5946ad628d5623f0b61300d88b0ce62e384b14a69676",
    ),
    ("operonai-statistics", "1.5.1", "statistics.fisher_exact"): (
        "56d39ce24159680a7d3676f940dfecc52e7ace7c602b629b2807aa0120f327b9",
        "349d555c614ed437674e8cf804e6ae93cd90245180fd4d7d90df722b146b349b",
    ),
    ("operonai-statistics", "1.5.1", "statistics.friedman"): (
        "285ba7ab2b977d988df069ce57c9bd51477d112cffa6916c2d683e078a807d9d",
        "d99b40d2d5d088be3c1fc4c9892c9f81b4a822d68f091be7e18df911b27b5315",
    ),
    ("operonai-statistics", "1.5.1", "statistics.g_test"): (
        "4ab6773180e1cb06a51dcd4f729248e160ab286c6380120f4bbbea0a314effdb",
        "6414e4e842a19baa5fb90dc39ffbd5fa6c76c3cbe4a0d96e91ecf5afec576390",
    ),
    ("operonai-statistics", "1.5.1", "statistics.holm_adjust"): (
        "82c4c5c31cf19cf2c684bd1f8ed798c406a670f2bbb13f60a202a3afbe354668",
        "104ff26b3d2dce0b5d7ddf9daa676db235c7deaad6fe866932dbf9239fb63d29",
    ),
    ("operonai-statistics", "1.5.1", "statistics.jarque_bera"): (
        "564fcfb9e72fa6b31ea905733d03645d4e2ec023bce30d01ac1aa8b1bd2e9a63",
        "3950f5e588ee0bbbd596b5873466185dc1977bb23317352ad3209e1c31ead90b",
    ),
    ("operonai-statistics", "1.5.1", "statistics.kruskal"): (
        "04876535a470f8577421272ff2a320b849f5fbbe833d62af7fd6c1a5b44e2831",
        "701501378640069c2b1b2a99cbbf464bdd33a640cb0d7993c8ab4f6374a7e65d",
    ),
    ("operonai-statistics", "1.5.1", "statistics.levene"): (
        "8ce1cfb12465e1e25465860b13534b47407e16d0b0e43311de4ce23f461dc1b8",
        "80e3772b96347660a993ce6c4357c7fed159eca9695cee9848faefb2d3d2c9c3",
    ),
    ("operonai-statistics", "1.5.1", "statistics.mann_whitney"): (
        "eca4aeb1c84f06749b82086e5ea2fc85d3e9c03f12784f1f7a4d838809cd802b",
        "845f93131ab4a4f8cea2b06ce48c6e606e1b1403d394c85b4467d9081930d9e7",
    ),
    ("operonai-statistics", "1.5.1", "statistics.mcnemar"): (
        "6e4b7203be4c8834416ad0a92525af7c22a3cb39eb7401c3d89770f22514e48a",
        "d851ccdfbcda0c98d852b90c8d7778fa018868b7bf581f011d840fa53340ab5c",
    ),
    ("operonai-statistics", "1.5.1", "statistics.normaltest"): (
        "967ee2c839fb29f8a1b06656a46527ab0549d86b7634dee0953d10b592a57825",
        "053453a941e2736a312eb00c307088f89219247ec17e02697d9494f59faf12ab",
    ),
    ("operonai-statistics", "1.5.1", "statistics.sign_test"): (
        "df965b5bc88934df4e75ac366bf72e7d075c5dd658d197f87b3858d59fd453e4",
        "6925b6839d34a77b65eb8fe837c0f2e186a19430fc5831dc638354c5cf3f759c",
    ),
    ("operonai-statistics", "1.5.1", "statistics.ttest_independent"): (
        "974cd52eae186ac7c61c18b9b7f2af2a78ab17aa4bf3e5973190d203ed3a9ea5",
        "782d4d3b90826a4209eb05311b81daafa6cb2b5bffbb24a2b3e9c0ae58643865",
    ),
    ("operonai-statistics", "1.5.1", "statistics.ttest_one_sample"): (
        "7a6dc1789f61cd37d2b4af8a1cc9277b41f433eebced42826c84e96f38eb2d3f",
        "b70a177cba583b35d69418750c899891ff4bfeea892f7fac60f082b46d05b70e",
    ),
    ("operonai-statistics", "1.5.1", "statistics.ttest_paired"): (
        "5a4809a8f5d28f58fc39dff57d7b7bfa1b97f427cdf8d8a0d1273059f57183c9",
        "560e60a07fcfffeab8ab23ae747629a1b07569e9c3479b3d64fe796ec3cd5520",
    ),
    ("operonai-statistics", "1.5.1", "statistics.var_test"): (
        "75c8dec9bf96b3e03428f1891d6e18070d5ef364fd1f7d1589492e16c6a22d91",
        "e7dd178ff28d3042016cdda7d8835a1b10b6cb3083374716437f5a89a3037fbf",
    ),
    ("operonai-statistics", "1.5.1", "statistics.welch_anova"): (
        "9b81de810f9ad86c6744018d0294a40022a5380d3824bc0de2722bf364df29d7",
        "57bdb32ef7a07707db6992cafe78bc99afc798e3c41bafdfd1a2473ceef6e625",
    ),
    ("operonai-twosample", "1.0.1", "twosample.ansari_bradley"): (
        "749f6617fbed80e715dbdf97091ab23144f8f9c21758c14e55a370e0575e6249",
        "a7f29d1ab843409296df583d1465dfaa68167373aa19d004e8f6dd4c8a8d1319",
    ),
    ("operonai-twosample", "1.0.1", "twosample.mood_median_test"): (
        "6ea4e2021084d1bd862bf9ede626c7563f1c96be5393384ed45ad2da3a313c5b",
        "a635587d769892b936259979e36aad239b82f34412e87896a40c25663201df83",
    ),
    ("operonai-twosample", "1.0.1", "twosample.mood_scale"): (
        "858c81b0fadfab11dd2e1c88ed1459cd5865d8ecf3b5a521a1e0c435ed116e62",
        "3162cffc5f853dc02154ad5a6c1c37ca2e66eb6dc90921ad55b6630a582f2476",
    ),
    ("operonai-twosample", "1.0.1", "twosample.yuen_test"): (
        "8674f25de1babbe0b3ba8e15b759bbb5fbe675292b4faaa14c3e8074b7250d56",
        "666407a9366e403649832dde65b0d3a68119c37256c5d7d85329453f7e729a21",
    ),
    # OperonSI identities preserve the reviewed source and comparison cases (docs/protocol/operator.md).
    ("operonsi-agreement", "1.0.0", "agreement.bhapkar_test"): (
        "7b606d5ac2d016114f19dd837517fab92e5871dc8bde953ec69d97d06b9fb76f",
        "cd58481c60ef9ff9957112b24bdf9aa2239a4c3100d12d2a8d34d4397a277973",
    ),
    ("operonsi-agreement", "1.0.0", "agreement.cochran_q"): (
        "17ffd5d2ec6aa759deb5619adbdea7a39d44622df27f06faabd2598831c35ac3",
        "fb7279441e78df64201ea7faefeea7db490fc217ffae7bd713b046b2c58579a5",
    ),
    ("operonsi-agreement", "1.0.0", "agreement.cohens_kappa"): (
        "bf8e3f190da911b86ac35cea7b3d506606f4226689067f7e9582de78a0ec69a4",
        "60d2616ed0a42f6c734b15d29563d6003132204677affad8b938a1e22399b340",
    ),
    ("operonsi-agreement", "1.0.0", "agreement.fleiss_kappa"): (
        "45204dc2e067bd0c1dc53683d5bf775574c22d25951c321be0d55d4f87ce17bb",
        "ebd845e3779082acfb9448cb3f279a786937a25f4557521b2fded19088dc64a8",
    ),
    ("operonsi-agreement", "1.0.0", "agreement.stuart_maxwell_test"): (
        "c6ae44dd194525f8ecacb2431658c66ee3025c7534d7f7b9364ca01449e2d1c2",
        "3cca80679ecf5c9b88009e9114f83288e4eedd2684ac624d0939660f3ea9d19d",
    ),
    ("operonsi-alignment", "1.0.0", "alignment.join"): (
        "7abb39c6a39bf3acc8e11e57303abbb2fbf3ed3f4fe66bf9a3c3045709888685",
        "5dc3cc0ac06678041d9961f1620cdb5c0c67c567c22bb1939c8fb7f1b9a3eb93",
    ),
    ("operonsi-annotation", "1.0.0", "annotation.expand"): (
        "35d077efd6e4c23406e02e393f2c077b116ed0f419e9fafcee08788ee1a549e9",
        "62b015c2c096718db459453fab0be2eaebad91ef301f179de5a7cc8a4550d83d",
    ),
    ("operonsi-association", "1.0.1", "association.cramer_v"): (
        "d30c88ca9e093ee24e12cff8ab2be169997bce98d1192287b1c0101d27878094",
        "9724e95bd755bceb9b6735715856214a184880a9f05168024472666c28d2a76d",
    ),
    ("operonsi-association", "1.0.1", "association.kendall_tau_b"): (
        "356afd195727aeb0a9a62e5c8e0a8747087377ff58d883f97e929638ec35bf92",
        "5678461ba497953e0a186d680aed0feafcd9a490e656eb9887376d13494fc5d9",
    ),
    ("operonsi-association", "1.0.1", "association.pearson_contingency"): (
        "9662873d0b0b1bfd6a2770aecff4e6f7997682ecb45aef3e50bb517ba1dc0f8b",
        "0b3c20c5db8ebb87522122ae46ad3ce61a8e39c6cce151c42280e7134330bee5",
    ),
    ("operonsi-association", "1.0.1", "association.somers_d"): (
        "aeda3efbf2022fdb57f31c6e4d5fdf32ca3ef882759a1c60b2e54a3918591073",
        "5a9b8fea7f6c55903c649bbdf5f97845dbceef1751582665432195b4d367700a",
    ),
    ("operonsi-association", "1.0.1", "association.tschuprow_t"): (
        "59b230d938545c4e03ba1fff85606eea951bde5ddba54d4a0d1b60d2e1c0a90d",
        "8157032a90797a55ecc641f913923abace11939a8e8dadcc4f8502165b6236ed",
    ),
    ("operonsi-binomial", "1.0.0", "binomial.interval"): (
        "863c04e19874859b4409ff22505a7e98c9dd3a89b5bac57bb7258fe168304c2c",
        "b68388d09deb99b676f3da146cc8c448a5ae638ef1dae6d4baecd2a2810ef231",
    ),
    ("operonsi-bivariate", "1.0.0", "bivariate.kendall"): (
        "67d09414c1e02190c73db5d0f9dd46e6f35ed5995558cd6f4284738e4e776efa",
        "c237db60351cc399903436b207d2ed459a8b2bf519755364b657cd089b47816b",
    ),
    ("operonsi-bivariate", "1.0.0", "bivariate.ols"): (
        "f28897e78884bc29afce2a24f9ba4dba8245bf9d4a93aa4e11c979a9b949a5ce",
        "fcb29702d3bc4608adb6dd219348c88958c10eb3be281f637eec7f9627db4a5f",
    ),
    ("operonsi-bivariate", "1.0.0", "bivariate.pearson_r"): (
        "8e3500e7c4e2146b51b31d15604d4b0af475e3bfd468b5dbbbee6a83d77a5ad8",
        "253f6b0c113991cd830f8a5c714a3f54ea2967cdc5e3569018d88f0541d0d805",
    ),
    ("operonsi-bivariate", "1.0.0", "bivariate.siegel"): (
        "cc093981be71c2dd2351c4c3ebc0f966c8633c8e51e05f8a5f6ab567dac8d6dd",
        "ba0067abde9d8b483342715fa61fa2aa546c26d2948b85dd0dc8cb7d13174e16",
    ),
    ("operonsi-bivariate", "1.0.0", "bivariate.spearman_rho"): (
        "be010a51e987c136c90f935c54d64ee4d8fde5cfb3b3c8698e2085c31adae7d0",
        "7f839f81c605a2ce35e38ede194638677c87a9de8eab95cce31e11b0249c06a1",
    ),
    ("operonsi-bivariate", "1.0.0", "bivariate.theil_sen"): (
        "4deef3ec82142b7579c642ff671ced33fc42df3aaae36c3d2cccfc3d1c697b89",
        "fc387744b9741607d5c49d315fac3e8d95dd5721a8cc068d1fb8bbc07eca875b",
    ),
    ("operonsi-calibration", "1.0.0", "calibration.calibration_curve"): (
        "9b8a6187a12d6ff6d2e2636ec74c1384277a2c6e9ecc819d6f08e42afbf74c52",
        "7494ed8a2bc1b591ed4139daa8a9c6436b596206650270c8ffdb0a9949ad4246",
    ),
    ("operonsi-calibration", "1.0.0", "calibration.calibration_slope"): (
        "796b61d0bf9722a87cd3a25b95b38810e505a9a29225dd044dfa141a528b4287",
        "3df5ac48255d96e53c898dd001bae8e839d25eea9fc1fd961cddaf447a754740",
    ),
    ("operonsi-calibration", "1.0.0", "calibration.hosmer_lemeshow"): (
        "f40055a39dc832b99a50d0080987f4ded9397882805487b6a473958cc3288421",
        "225bb5ac9189f0ad74962b1ca970ca16a29022b4fb972bf900c5f8f4d9f80000",
    ),
    ("operonsi-classification", "1.0.2", "classification.classification_metrics"): (
        "11f9ef024bd1375cf203771817cea4286217efb699f2b0592f11729dd05d6921",
        "9b3804c51b92e2453625e84a81f68d9a3f79abb16309b5e229d1c94f54cfa331",
    ),
    ("operonsi-classification", "1.0.2", "classification.decision_curve"): (
        "0ffa7b5e44727bdcfb6548a5b43ff1666624df357268d6d2f2546a489d34fa0d",
        "a983b46b32ecf0a87f040d98957b87b88b80920f4af4fc25c4ea7839f7283c42",
    ),
    ("operonsi-classification", "1.0.2", "classification.delong_auc"): (
        "32830b91d7b2d9330e8fe788c945ebb19842ff5457ed82021777aaa6c9d408af",
        "f5b5ddf0360dd231c78aa03e0a3b5d34dc8e8324bbf54c9520006031e28cd843",
    ),
    ("operonsi-classification", "1.0.2", "classification.precision_recall_curve"): (
        "55cf03e24fe83f98f32b72f46fde1b0fef8b9d1c379a62b90f341edaa980d806",
        "c3ed9afba791596a5da07c749a9a94b85779eda38fcbe127484946c141ca224f",
    ),
    ("operonsi-classification", "1.0.2", "classification.roc_comparison"): (
        "de7c488cb3e72e692b02a52fd99bb3241d84d45739cee2610ed36d2988a829d9",
        "fcbd4fef04d5a04c86135c24f025cd187062900589f40f3729df5698831f18f3",
    ),
    ("operonsi-classification", "1.0.2", "classification.roc_curve"): (
        "bdafb2e13ca8410760d76416f3c9699272ce5d3209df15c2352f0e6d4a283b0d",
        "e807d8520ceec1568820740b9b6e11556c471abae294727860ab482bf4d98b11",
    ),
    ("operonsi-classification", "1.0.2", "classification.youden_index"): (
        "aef52405a3ac0e4409de6892b37dfda1bdbda46d8f6b5a889c814f5fee6fee50",
        "17c8281bae232fae787112073b774b08eeb8299e53be7d7c3d0ae0769bec5a4f",
    ),
    ("operonsi-diagnostics", "1.0.0", "diagnostics.breusch_godfrey"): (
        "18f6ad14e898ccb8636b6a464bf67665658ef76633ddf7f7c3c15e09ec7936fe",
        "91abad03ea7c2f3624bfdd76db7b62d61ac75f469e28fa3ffeae0ac33e75161b",
    ),
    ("operonsi-diagnostics", "1.0.0", "diagnostics.breusch_pagan"): (
        "992cdc321562239b44e7fab1dddb9e853ea1ebc759c09a7879ac0b5ff406193a",
        "b5ebec759a1bf2bd7d7652c0d380144613c4c93e9231a01249f9210fe93676e6",
    ),
    ("operonsi-diagnostics", "1.0.0", "diagnostics.reset_test"): (
        "3c7da30f283c32d88791f3779c51d205ea7615cc44df9928625138b2e0a977b2",
        "d1759bbda9798224786ae2e6fdb28f7dd4245db73018e4b77a9a834bc1b3769d",
    ),
    ("operonsi-diagnostics", "1.0.0", "diagnostics.white_test"): (
        "d7055f083f02565f18cab9154fe63c6f7dc1564937686904a10bb2abf744d509",
        "2a1eb0e0c79313f03b6abcbf4516b36968a76d4cba63275137abf6524d66fb2d",
    ),
    ("operonsi-forecast", "1.0.0", "forecast.binary_set"): (
        "083a3d0b3eb75c164c8b657d426919ef26e0f4efec64c3fac4510bf5bdcc3daf",
        "5ec03c041c498de499ce25b588a71a713dd3311f7e585eba3f245d3bd80abb83",
    ),
    ("operonsi-forecast", "1.0.0", "forecast.changepoints"): (
        "7f378b2ee31e90f1f88f17890cc20c89de6df1384c0735c6b3b3bc76d5c5609c",
        "cc08f62d97345990cf0c10be773b3c67ec5cf2bd625a1fcdf5756631294bfec8",
    ),
    ("operonsi-forecast", "1.0.0", "forecast.interval"): (
        "d337d9e13c231dfecbe5c90b15eb59b0a935b83aa6d515c27a9e565dd608878a",
        "9d78fdc4c97304f052dc6e5856347876b9dbc6ffabf48086c7bb016a4427771c",
    ),
    ("operonsi-forecast", "1.0.0", "forecast.local_level"): (
        "76bf104fac4d5880e42d711b866d3d434ae9744aac08c422e32de37b0bce6ee7",
        "b6df96082bdc9dac2d8c9a5a11294d0ba370007a29008b0035c4ce052ab67a37",
    ),
    ("operonsi-forecast", "1.0.0", "forecast.viterbi"): (
        "6241734e48257419ac9b283a9003e90dc38279adf0e21477021275a801a8becf",
        "4034105bb529bb7548f70ddc3c2b3ed35b008a7d135d8a336385e12516268f9f",
    ),
    ("operonsi-glm", "1.0.0", "glm.gamma"): (
        "894a3e0ad51b6a0b8e5bb66670ea0398aa655b6cd46e5f3cf6d93cd4d6e92b62",
        "67c81b9cce730446d0380339f41f0876762955b3c9a54c32b8a7aa4b81810099",
    ),
    ("operonsi-glm", "1.0.0", "glm.inverse_gaussian"): (
        "2f7f4d7d97eec8a305118225fa4c74b43a1442a3ebb3277dc45e0f82a4505148",
        "52feff2cf5e46def0483123f630508a3dd667e9fbc31a9248f1946caf2f2a230",
    ),
    ("operonsi-glm", "1.0.0", "glm.negative_binomial"): (
        "f5ba3c079494b6926a513789d8742d38af684f4f5bbc9fad79a4ac403bc89c29",
        "a512ffea5b3073a5c25c3db9ce7d6de658442a30a7fa246709cf20ebcf678344",
    ),
    ("operonsi-glm", "1.0.0", "glm.poisson"): (
        "305c8d1bc8fcdb3e57339f341bf4aab74357d4963ffa546d2dd4e267816d6d48",
        "3e24fb838a1e3ac4300af3efcd7f0d3daa705e6e0d3bb9c85dd175e2de0b695a",
    ),
    ("operonsi-grayscale", "1.0.0", "grayscale.otsu_mask"): (
        "1fb38859b92e01a6760b8f83fa0c83fc1c05288b3f9677ff0b501eb77d3aa9f3",
        "f28450753bd38bc9a7ce8aafa3583386ff310011e90f3fffe99693542082743f",
    ),
    ("operonsi-influence", "1.0.1", "influence.cooks_distance"): (
        "e9a836074d8df79afdfb198e8f27af986df8cd35f7b0dae811ecf5317486fc74",
        "984b19c3dc9525bd9f6bf247e687257a1680d295a3399d72717b16d963fd21aa",
    ),
    ("operonsi-influence", "1.0.1", "influence.covratio"): (
        "c5a85466c9a962e4f9d73949843dc9868892ce68629b7229b14a559ec99ae850",
        "0ee05f20e39de045e89ac7bf237970e7bf1494186de97ab92d5eb1c904ec1b27",
    ),
    ("operonsi-influence", "1.0.1", "influence.dfbetas"): (
        "3b387812c1967c98c6efe90f102e2cc1127ec0cc588da7ed4d04dd660f898f8f",
        "de46b4f6b96e0f5dbbc7b5d4946290f90f0e6500b728685d1f09be5b88f3c716",
    ),
    ("operonsi-influence", "1.0.1", "influence.dffits"): (
        "b6d5b5b8004f8557f77c815e3b20d65a6dfe87cb1677fd93522b2b2b6495f7e5",
        "cf077905064a1c732b364173c1f089d8fde41e13896299283a15f95d1b81cef9",
    ),
    ("operonsi-influence", "1.0.1", "influence.leverage"): (
        "637b0ba80787d73b8b8f17424206e8f54a37253d27115593fa870345451f1783",
        "258e477dc0ba32e60383c85856f304dc775b270e4ba61af06e687f3231015554",
    ),
    ("operonsi-influence", "1.0.1", "influence.press"): (
        "dde92b3727bca6c892a933dd16f5e0debf4a018749946fb509e6eb963f861d04",
        "933f95711c7157766b5fa41c29ef3a45fec6193885d82837f2f00d39bb3b6d7a",
    ),
    ("operonsi-influence", "1.0.1", "influence.standardized_residuals"): (
        "01d384322d6cbc3470538a3169b6f0dd16eeb151ac9f1508cdde4db56ae7c023",
        "5741367af927956b7c11f15623614df25295e63680b7bd5e25831d98f01588d8",
    ),
    ("operonsi-influence", "1.0.1", "influence.studentized_residuals"): (
        "95e9ca58b633dc3bfaca6f45155f1f904c320c2fa92fb77c8853d99997b1ca3f",
        "f001db5758fc9ec76545a8ad1dcbdeb5b68b210a927d8cca6e843097f75ddd36",
    ),
    ("operonsi-matrix", "1.3.2", "matrix.cpm"): (
        "86e94678459858ddb448742b5ff0e6698873aaefdb38c1774c42a1f1a1f594d6",
        "b89a7ebe25137266268f86375938620f83d1cd1b771c8b7281922fe6eac04b6e",
    ),
    ("operonsi-matrix", "1.3.2", "matrix.read_mtx"): (
        "c0d12dd1473aa9b3608a0229a15084ed492aa3b5c7af78119589ceecfb02d7a0",
        "8a4ae1747dbc66ead9a0d89b4bbee388559f6c659d84b8cdef88db971208dc9f",
    ),
    ("operonsi-matrix", "1.3.2", "matrix.score_difference"): (
        "ca665a64341dbbacc0cb64b1263024ad9946a4af8befd4a16976eef3e6c4c18b",
        "e01b309f9b6d83d214ff7af8696b758b4d182cf4bb5c517ca6514e4cf976c659",
    ),
    ("operonsi-matrix", "1.3.2", "matrix.select"): (
        "90b2580442ff4106fadd168ee5c98b976d3f5271d24246e31eb9b628bf487b92",
        "e685fda5f26396810fa338f4d3ae1987fd4213410197ae6e9fb6673de92eaf01",
    ),
    ("operonsi-matrix", "1.3.2", "matrix.to_mtx"): (
        "2fc42bdf31b8e6528c51b015eab1808d29714cecefc93a03725ef6430cc003c9",
        "e5871e4ffc5edb666a9d1d66b4d990c195d260275e84facb4766c73379cf1bc7",
    ),
    ("operonsi-matrix", "1.3.1", "matrix.cpm"): (
        "fe99e2b816f1bf98a1380a1b97a9b388d10c71b8c2b50c6db644ccec6d6cb879",
        "b89a7ebe25137266268f86375938620f83d1cd1b771c8b7281922fe6eac04b6e",
    ),
    ("operonsi-matrix", "1.3.1", "matrix.read_mtx"): (
        "b027b323e80dd588947996ec63bcb180fe8f35159d4ae914a97914d08e566ff7",
        "0ea7486e6fb96e840338da8359304a2355ced52ce7c8089ee77007d93e99a874",
    ),
    ("operonsi-matrix", "1.3.1", "matrix.score_difference"): (
        "cc598f31a15ace4fc7d476df3aa4c7f4a61aa2384860dcf8cbcec2b825f96600",
        "e01b309f9b6d83d214ff7af8696b758b4d182cf4bb5c517ca6514e4cf976c659",
    ),
    ("operonsi-matrix", "1.3.1", "matrix.select"): (
        "7fc5cde29442e4d857df1373fee465490044cdf56349ab581a317f7f8b55cc14",
        "e685fda5f26396810fa338f4d3ae1987fd4213410197ae6e9fb6673de92eaf01",
    ),
    ("operonsi-matrix", "1.3.1", "matrix.to_mtx"): (
        "f492ca756fcc1aeb9125b959735ce7b5f8c1b397052f333cb806f5afe377bc5e",
        "06fd99be23d808082aca5b0865bd602babdd9bb0782c55e026a2382c860f340b",
    ),
    ("operonsi-partial", "1.0.0", "partial.pearson"): (
        "d7896885fea3bed07b71c1bbaae3f85074077a4889c9b1180c50198b78f5282b",
        "c85df25e420e585bba3776937365af44095ad049f924551363f5af44e3b8a0df",
    ),
    ("operonsi-partition", "1.1.1", "partition.adjusted_rand_index"): (
        "db37f66f714b5e66dcea921e4449566e8f156f7bed8df3dc5cb77b4676300f49",
        "82ec61c68ef23d67787a6eb2dd77ee1d42438c43d52ca3eaaee08913e47ff69c",
    ),
    ("operonsi-partition", "1.1.1", "partition.fowlkes_mallows"): (
        "fd20d89e63a86840766e7ef0eac0ea7caebf523d5ff86b21d7d1cc617edf5626",
        "7af47a131689deb71f49eed95e77d262cdbedd79477e5d9afed810792ec5ea1f",
    ),
    ("operonsi-partition", "1.1.1", "partition.homogeneity_completeness_v_measure"): (
        "a027ff2b444f52e834da285d7dcc00ea3b07d36ce05b95a7681a05f5f1f67705",
        "90b0015df3e658640bafd3dfe7c9b9907bbd1ae8f8b5ea1e25e6840e9da61d60",
    ),
    ("operonsi-partition", "1.1.1", "partition.mutual_info_score"): (
        "55948d97085fa0ceeb63fc49835b87ad48edc0005d2dfeed197a033aab81fa28",
        "c38e17148fa23bee188a34cd676352826cb083923a48cf21958d358b052defc8",
    ),
    ("operonsi-partition", "1.1.1", "partition.normalized_mutual_info"): (
        "4d62f4867546db65db84ad0fbe0d4a673fc0a9cb52cc421ba061fbdb764a5abc",
        "56c19e413cfe660aac82eb55610e5c595f4a369db8555a7b014ee4d81bb6df43",
    ),
    ("operonsi-partition", "1.1.1", "partition.pair_confusion_matrix"): (
        "400d614143c6ddf1dc02e6f14f4cf67cab164be38f656c37afa6818f5d913316",
        "c1f4667ce3d16b30f8ac09aba53d530d3fac36008cde957af636d549035a2845",
    ),
    ("operonsi-partition", "1.1.1", "partition.rand_index"): (
        "6c12880ec3e5748e102458c1a6b3bbcd8596fa6535f1fd15f7033e211920446e",
        "7d20742f0aeb36c8216b573efc602eaa9de2a74adc55fe93baca1a3b9cc847f5",
    ),
    ("operonsi-partition", "1.1.1", "partition.variation_of_information"): (
        "02f278b13bdef0c72e8ed2f249a223ab9ce8b2f615d5916fcde0447fb726acd9",
        "b2753177b57a3fe41e77b95d5dfed65d5ec9beadf8025906f778be203813fc42",
    ),
    ("operonsi-posthoc", "1.0.0", "posthoc.conover"): (
        "544e20af321a951859516569eb20dad0e308cac61bc7f58b36da9d4fb6469001",
        "b76404903a96b4d16fc97e023e665080a048829f459556d7c00f9336dfc4bcc0",
    ),
    ("operonsi-posthoc", "1.0.0", "posthoc.dunn"): (
        "b0d30e55d63ae960478909744635e564ba99e92a0d5b8efa16b31cdb3637f57b",
        "a48a55f72b6fb92fb9af7f900e2ffb6fb54c8f3b4b8041aeb0aa17e3e4a4425c",
    ),
    ("operonsi-probability", "1.0.0", "probability.correction"): (
        "6281f242d054416869658ca9063e025f088fa0144cb9165d5724cbdf30d5cb7c",
        "4a746f9c2e8b43c5f391517b59f7dc01bb3b6628985b417401fca1e467184759",
    ),
    ("operonsi-probability", "1.0.0", "probability.fisher_combined"): (
        "5ba449df7fef31af2207392f788a28a43350b2acd14c4cf338b4ae42dfb24916",
        "3a43aed141098e7b8d59f8f84879cf28a6595d584883422e99ce9776248f1b76",
    ),
    ("operonsi-probability", "1.0.0", "probability.storey_qvalue"): (
        "72ed8c9411401bf1ccd5b544272ce48f5b3625f87ef9c79e7d879f69662be610",
        "f3dcf6fcb59da628affcfc3f32154fbd738de1848569fdf34464a0515ee8ac87",
    ),
    ("operonsi-seed", "2.7.1", "operonsi-seed.describe"): (
        "b45020e83428e89c700168792647fa9957c745d06e07331b3fde53a0fc2284c6",
        "eb237bada4f97b2f5d55820a49a127e7669ddb4e8db810a6837042bb7e60cff5",
    ),
    ("operonsi-seed", "2.7.1", "operonsi-seed.impute"): (
        "b9f083b545e5ef77900e8082c424a9a1b64779d4499a7bfea334eb48316b78c9",
        "aedf24a95311b9fb5670039037e099b030a8960515d9404a82804d61eb83fe05",
    ),
    ("operonsi-seed", "2.7.1", "operonsi-seed.log_transform"): (
        "89087687ebfaf74b1490bf1136c9b723787b345236c82328c3d9930b34f0b264",
        "2aa32e8d2c0003e9cfa02d5f0ccadd3582e255481590dc70a5fb9cd1e4745921",
    ),
    ("operonsi-seed", "2.7.1", "operonsi-seed.min_max_scale"): (
        "07b27ef94c79182815e9b340592a6d9d5583cab4236af908f309e49f3416947d",
        "9e87169922c06d6423ceb7aea3fb127cd97e2374b7ed1956b2fb4629957726c4",
    ),
    ("operonsi-seed", "2.7.1", "operonsi-seed.missing"): (
        "e432ff2a19d617dcc01a6c7c1f0fe03791248c8a2ca9259476c8585a6f5aa3ab",
        "71e5e990a1c4d882d1ba65550c98bf34e6164cd8f321ddbd19a41690699c996a",
    ),
    ("operonsi-seed", "2.7.1", "operonsi-seed.rank_transform"): (
        "4f892fc9cb186692df8d0c6d9d4500ccd832312f76194111fa6767d92af78078",
        "eecc5a4b1a86be428b537b6087409bede6cab98476504457a8bdcd922d0ebf3f",
    ),
    ("operonsi-seed", "2.7.1", "operonsi-seed.read_table"): (
        "cb62f61fdd695b2ecd444b322617dacc66abf0ab52c2544810a56cf957a151fa",
        "8fa7f3103855179cd266c799dcdb33932bbe452d032f3a45271393a42a2a4660",
    ),
    ("operonsi-seed", "2.7.1", "operonsi-seed.robust_scale"): (
        "17fd83e323540c5cfc044f0d0a5dfa457847140e6a7efdab6220d6f6786c2112",
        "feea35dc5bfbf51f7038156b6f3ea34ded65b6eb5825ae48c351091173856a5a",
    ),
    ("operonsi-seed", "2.7.1", "operonsi-seed.scale_features"): (
        "10a051c2b0f8b01d9690abb044ea0b865179b2697843a1fb2808cebdccc429a9",
        "5ae45c28378b288a3b7ea055d78764b207bf7a8009ff0f49b7064b3cd350734f",
    ),
    ("operonsi-seed", "2.7.1", "operonsi-seed.softmax"): (
        "ba8e6cfee0464ff73f24ae519bcf68f78ea4e1075ee9955009ca45cf20776310",
        "4a40ac28c728bc1c370320c2921e2b01be1b7b149ec64e32b94efc4898b59c73",
    ),
    ("operonsi-seed", "2.7.1", "operonsi-seed.to_csv"): (
        "202b8606e402ab689ed2e158c8f1233281c8ca211659d08a6d00d931f61cc18d",
        "509de3c5c42d9fe35c11eb16772086f5a314439425a9b6d6e6004796f4987e82",
    ),
    ("operonsi-seed", "2.7.1", "operonsi-seed.transpose"): (
        "19590501cfc7ffd152855fb2ad5111e8ded724abb6353fb26c5001b253cf7d0a",
        "de1923151c85125cb24e234c4ee564d47a7c5218872b806f887daddd40fcc9ba",
    ),
    ("operonsi-seed", "2.7.1", "operonsi-seed.winsorize"): (
        "fc88df3c5a4da63eee6d333faffb4fa62e1ba26e398b9c0a99086068149434c7",
        "d47556644cf32e77cc1ff789b2007f90dca1ef01a4f190184da8bf93f6d61bce",
    ),
    ("operonsi-seed", "2.7.1", "operonsi-seed.zscore"): (
        "c0d80a4df1ce99087d97d84b0450f12b408901de4e1a3e9c4b8f8453e3f1be34",
        "a65e43ea957cd91076d4a46664b551a0c7fc154c9a97dc7e6990a87361fe7684",
    ),
    ("operonsi-similarity", "1.0.0", "similarity.sample_matrix"): (
        "b1594d2b8664d849ba92d68f455b216845f59f71ab916f8d75db61ceb1f19a86",
        "eaa39968f15b5e1e9d304522df1682fecde67b0e3c09773eea8a257b4aea6a28",
    ),
    ("operonsi-spatial", "1.4.1", "spatial.agreement"): (
        "08152c9dd320dab95c96015a4194d2fe97fb801e6a86d57bd9b4a94862cf6997",
        "13b0311435b5d2cb97a28a9fa4429384095d6fce4e71bec1937363eab00309c5",
    ),
    ("operonsi-spatial", "1.4.1", "spatial.neighbors"): (
        "84cd5bdb5a1173aeeee2e2c223515b407b2b9c456f6b7d2dc1cda1303e18eaa1",
        "b9a1361866f71032fc86467aa8bee60e1efa3d393b101e420a6907018da11b88",
    ),
    ("operonsi-spatial", "1.4.1", "spatial.normalize"): (
        "dc8941c394d9518a4401ca14c640eddab53824e9333fc696be0ec66ad79cc72c",
        "61f1b8f8d35dcabb3c419ea7515450a3b76b09c9c43e7064a5465286e00649e2",
    ),
    ("operonsi-spatial", "1.4.1", "spatial.partition"): (
        "c420511a3fabd135aad2cf87e9ca4f8409eadfed6da34b472f556df54ca6a966",
        "cabd6a0c3b2b0ab57cefc20f92e25a13d9aa437f23e45609e1bc211a89500c7a",
    ),
    ("operonsi-spatial", "1.4.1", "spatial.read_reference"): (
        "8f30660b2611284758851d2967b49eb74358c07cc082f74580cf4889f46d1bcb",
        "0800ec83586424d4464cbe769999477e3011f18b5054eae571490c5383f09ba7",
    ),
    ("operonsi-spatial", "1.4.1", "spatial.smooth"): (
        "7cc3dc11284d49e3ad0c9b307c11d0a333f87465b139a502ee9eaa3fef39021b",
        "50cdf9ce2bb45cfa6a8b0766d5e93e88e2022054dc671c7caec502f456621688",
    ),
    ("operonsi-statistics", "1.5.1", "statistics.agostino_test"): (
        "1a6961ccc0b626d6d8f0313d6cd396d45ae6606c046f3bc3545bd743484c61af",
        "5847ca640191462674aa3f48279578c6f9b8b95f5d9c5beaaafba1baa4321ac1",
    ),
    ("operonsi-statistics", "1.5.1", "statistics.anova"): (
        "452ed0c42ddd76a006994ce322128c97090b90a0c3bb4bb7dc7f390529fcec67",
        "60b1e86c18eb2e4a331bcb132d2fc4c89c4385117b903e7fac3fd08ae6a23612",
    ),
    ("operonsi-statistics", "1.5.1", "statistics.anscombe_test"): (
        "ee1f037b0daff9ec1f1d66c2546849b6b8eb46346ada30b72511b0606938d144",
        "cc5ac18b393f59fa7664e001c3f05bbd84b70fa0863e4d4619d02f746d12efe6",
    ),
    ("operonsi-statistics", "1.5.1", "statistics.bartlett"): (
        "673baf4cb270d144648418eca504b76d487f48573532ff1298a118e8a41cdbde",
        "19d3750c19f722f6e665678e01bd1fdc44690c7135e427f28caa5817de119f2b",
    ),
    ("operonsi-statistics", "1.5.1", "statistics.bh_adjust"): (
        "f490abcecf26021fc6fb7b20cd8a5d62a2aed5ade1c98cf2bef566765f08d079",
        "d7e89dfa5affb82f0ec30de76e55535420ea7229d6ae48528e0f25de06e98428",
    ),
    ("operonsi-statistics", "1.5.1", "statistics.bonferroni"): (
        "c9f15636ee3fd6baefe608434d27a471b06d46776a1449aa0f30cac62386a8e3",
        "72e2420ea5ed54b5e2777e06e8a6338073f119b7daf4d7d34c4a119281dcfe5d",
    ),
    ("operonsi-statistics", "1.5.1", "statistics.by_adjust"): (
        "e2e72dbbc336c5aa60fefc6c755f560206e4df00da4945bd31600642aee70d1a",
        "1de3ec0b9930d136e585e56ed7d2761cb83ecf0dc8a6696759a9208dc1a20001",
    ),
    ("operonsi-statistics", "1.5.1", "statistics.chi_square"): (
        "98f54165fdd2a91e9ace57f36afd826db42b2f63191c0a1b92ee46bbf291f3ee",
        "c6c56d24ea7e9748593a5946ad628d5623f0b61300d88b0ce62e384b14a69676",
    ),
    ("operonsi-statistics", "1.5.1", "statistics.fisher_exact"): (
        "26a975e1c7582c37e7c5b8762ae75073e566f494c836fb780a4cbd94b3f89900",
        "349d555c614ed437674e8cf804e6ae93cd90245180fd4d7d90df722b146b349b",
    ),
    ("operonsi-statistics", "1.5.1", "statistics.friedman"): (
        "8726aa2520c9eccc2c4175722057ff102538c92be95c5ce6ca4048b2015455a6",
        "d99b40d2d5d088be3c1fc4c9892c9f81b4a822d68f091be7e18df911b27b5315",
    ),
    ("operonsi-statistics", "1.5.1", "statistics.g_test"): (
        "1ad6ca9584af91e4dcc8ba1b02302ca7a0af1f9345d20adb9d0b31fb58ede883",
        "6414e4e842a19baa5fb90dc39ffbd5fa6c76c3cbe4a0d96e91ecf5afec576390",
    ),
    ("operonsi-statistics", "1.5.1", "statistics.holm_adjust"): (
        "c4df2300b51c0fcda30fd9036c37c855548530d772a7f616f13262a52c78eca4",
        "104ff26b3d2dce0b5d7ddf9daa676db235c7deaad6fe866932dbf9239fb63d29",
    ),
    ("operonsi-statistics", "1.5.1", "statistics.jarque_bera"): (
        "c1e16d7e3a5d23489305e3b247640fc58555b543eb5616be71a01cb424f2c5f9",
        "3950f5e588ee0bbbd596b5873466185dc1977bb23317352ad3209e1c31ead90b",
    ),
    ("operonsi-statistics", "1.5.1", "statistics.kruskal"): (
        "16adbc020555cafc58694c43c9ce958b86c14d528c68f25d86bc3a93c069ddb3",
        "701501378640069c2b1b2a99cbbf464bdd33a640cb0d7993c8ab4f6374a7e65d",
    ),
    ("operonsi-statistics", "1.5.1", "statistics.levene"): (
        "a1336041eb2a3345d42321eb0601915927be1c79e12515da9dc33afefe19c03a",
        "80e3772b96347660a993ce6c4357c7fed159eca9695cee9848faefb2d3d2c9c3",
    ),
    ("operonsi-statistics", "1.5.1", "statistics.mann_whitney"): (
        "eefc1a98ff3458936c9789b78a8a5a704cc932bc27e5c76c0345d30169410f3b",
        "845f93131ab4a4f8cea2b06ce48c6e606e1b1403d394c85b4467d9081930d9e7",
    ),
    ("operonsi-statistics", "1.5.1", "statistics.mcnemar"): (
        "fca9b7c053a504d24c6b53df4a12e120aa8ddc78b75cc6acfb6b2ad35e4d15b7",
        "d851ccdfbcda0c98d852b90c8d7778fa018868b7bf581f011d840fa53340ab5c",
    ),
    ("operonsi-statistics", "1.5.1", "statistics.normaltest"): (
        "e1a293f95c842a9000d5b6b2882749ee21e9d49cbf4b7272666877c510182acd",
        "053453a941e2736a312eb00c307088f89219247ec17e02697d9494f59faf12ab",
    ),
    ("operonsi-statistics", "1.5.1", "statistics.sign_test"): (
        "3a3012db0e52e01fabe59909a86ee21d63bfc9a6a630dd261f565cd855a173e0",
        "6925b6839d34a77b65eb8fe837c0f2e186a19430fc5831dc638354c5cf3f759c",
    ),
    ("operonsi-statistics", "1.5.1", "statistics.ttest_independent"): (
        "d9ba16c997c12e2cfa4446a9dcc0f02932e7271a6f75b3f55ed91557a007ac59",
        "782d4d3b90826a4209eb05311b81daafa6cb2b5bffbb24a2b3e9c0ae58643865",
    ),
    ("operonsi-statistics", "1.5.1", "statistics.ttest_one_sample"): (
        "6ba5a92aa3b508d32af0caff1f8fb0351ccbacdaf2d7cc776bf11d7e2d01bdc5",
        "b70a177cba583b35d69418750c899891ff4bfeea892f7fac60f082b46d05b70e",
    ),
    ("operonsi-statistics", "1.5.1", "statistics.ttest_paired"): (
        "725d7daec6f3c718b66e694e8076978eeeaa31b56246da7dac4f730c1194b00a",
        "560e60a07fcfffeab8ab23ae747629a1b07569e9c3479b3d64fe796ec3cd5520",
    ),
    ("operonsi-statistics", "1.5.1", "statistics.var_test"): (
        "07168413762129c2c435e04244d57039bf3b43ad8b2f8ea7a0d81e376c814e71",
        "e7dd178ff28d3042016cdda7d8835a1b10b6cb3083374716437f5a89a3037fbf",
    ),
    ("operonsi-statistics", "1.5.1", "statistics.welch_anova"): (
        "3cf022aaa2001a1209dbec7d8157c8147b343b10b7bdd94cdfe7bd47e656a228",
        "57bdb32ef7a07707db6992cafe78bc99afc798e3c41bafdfd1a2473ceef6e625",
    ),
    ("operonsi-twosample", "1.0.1", "twosample.ansari_bradley"): (
        "01e8e2efae3d93b2d219d94a2fa9f165875a17f2d07ba355e4e957ed6f42803c",
        "a7f29d1ab843409296df583d1465dfaa68167373aa19d004e8f6dd4c8a8d1319",
    ),
    ("operonsi-twosample", "1.0.1", "twosample.mood_median_test"): (
        "8aa379a4576aba4e3e4721d4677d597e966c51ef3e0931244239686ed89e1618",
        "a635587d769892b936259979e36aad239b82f34412e87896a40c25663201df83",
    ),
    ("operonsi-twosample", "1.0.1", "twosample.mood_scale"): (
        "668ff5fde25d0a6e9b1bfe0671e0fc26c53f174129f8cf65346575da3bdd0f05",
        "3162cffc5f853dc02154ad5a6c1c37ca2e66eb6dc90921ad55b6630a582f2476",
    ),
    ("operonsi-twosample", "1.0.1", "twosample.yuen_test"): (
        "ac708d87ed417b3c7ccdd71196488d52e73f5cde0457449c2b024b3a92b449f9",
        "666407a9366e403649832dde65b0d3a68119c37256c5d7d85329453f7e729a21",
    ),
}

# Only these already published identities could have produced records without
# port digests. No record field can authorize an incompatible graph for execution.
_BEFORE_PORT_DIGESTS = {
    ("operon-spatial", "1.1.0", "spatial.agreement"): (
        "c3f667277fdc1f39c7c4ef09f83fc2c8bef143c2191972c41291df23844b6b45",
        "7066858df7c5c1e502f2c264f26987f74e1a018e8acf3e8b31fb7a8a1b02e87c",
    ),
    ("operon-spatial", "1.1.0", "spatial.neighbors"): (
        "08244a78b0ce51e02c37caaee421dbc8baafeeefe7215e4218c595567bffcc33",
        "48e61f4cbf09c8dbe4b0ea925d1cbe7b45dfd60b829be44498f38ff134ffab63",
    ),
    ("operon-spatial", "1.1.0", "spatial.normalize"): (
        "9e7c930a3ab4715188eb4d61fdb302832e653a853903bb30871ddb585eed59b2",
        "61f1b8f8d35dcabb3c419ea7515450a3b76b09c9c43e7064a5465286e00649e2",
    ),
    ("operon-spatial", "1.1.0", "spatial.partition"): (
        "c05118fc12c681e09ba333bde6af55a815344a584a485697be34219b6635db69",
        "cabd6a0c3b2b0ab57cefc20f92e25a13d9aa437f23e45609e1bc211a89500c7a",
    ),
    ("operon-spatial", "1.1.0", "spatial.smooth"): (
        "1280b02205797e2277066e33b9ff5a6357337a1a8b9bcae46fd495c8c58676b8",
        "0ec48c3f7170994bd106224705a0db75fd76dd9e4abfdbbdbcba3a01aaa62f7a",
    ),
    ("operon-spatial", "1.0.2", "spatial.agreement"): (
        "88d50d61426d9d8d753963933a52d0020bcf133f70720c44ff27d556b3bb2aea",
        "7066858df7c5c1e502f2c264f26987f74e1a018e8acf3e8b31fb7a8a1b02e87c",
    ),
    ("operon-spatial", "1.0.2", "spatial.neighbors"): (
        "51452827f31c0ab2f44e91a38308871d759a7df1dd61806cd5343dd3fc2c9077",
        "48e61f4cbf09c8dbe4b0ea925d1cbe7b45dfd60b829be44498f38ff134ffab63",
    ),
    ("operon-spatial", "1.0.2", "spatial.normalize"): (
        "d5ed607a033348b1bbf94a2ba1d7f22387007bedee598cb8aa316c9aa102b4df",
        "a418cdc774c3a7267feca87a61a1e6ad769a429ae83d4644c7d5d35744478030",
    ),
    ("operon-spatial", "1.0.2", "spatial.partition"): (
        "86e5f31316532a317c2eafcd2bbb6c86ebabc81cd33d3e26c3546d7d50973ddc",
        "cabd6a0c3b2b0ab57cefc20f92e25a13d9aa437f23e45609e1bc211a89500c7a",
    ),
    ("operon-spatial", "1.0.2", "spatial.smooth"): (
        "010d5bcef084bfb9d86b0ce2c98adb5b3dc12a2023cfdb81968c0c9015da9eb9",
        "0ec48c3f7170994bd106224705a0db75fd76dd9e4abfdbbdbcba3a01aaa62f7a",
    ),
    ("operon-spatial", "1.0.1", "spatial.agreement"): (
        "0b106986575c5eab97b8646fa95d62ab9f93de447f56a29497bde9899a56403c",
        "7066858df7c5c1e502f2c264f26987f74e1a018e8acf3e8b31fb7a8a1b02e87c",
    ),
    ("operon-spatial", "1.0.1", "spatial.neighbors"): (
        "f92341551d579fc809e65f1012919f9cb7bb07c0af8a18481bb241dfdf0cc023",
        "48e61f4cbf09c8dbe4b0ea925d1cbe7b45dfd60b829be44498f38ff134ffab63",
    ),
    ("operon-spatial", "1.0.1", "spatial.normalize"): (
        "30fa10a56be42daf0217adba315efcef7aac86ca8d636b0c31198849bab466dd",
        "9a848f8b4877104eaf1951c3ad2a39276d8a1dbf7130411eac23d53bd53de5ab",
    ),
    ("operon-spatial", "1.0.1", "spatial.partition"): (
        "e7a0de2cbc8c5d320f95630ff8761c0af1a67fcba70b34f94ffa2188bd9855ee",
        "cabd6a0c3b2b0ab57cefc20f92e25a13d9aa437f23e45609e1bc211a89500c7a",
    ),
    ("operon-spatial", "1.0.1", "spatial.smooth"): (
        "e0429bbfce2f45143693ee9ad53af39527c79ceeb1e58006df87e2272570a4bf",
        "71be74747e9651dc889d788a1ff7c8320978dbd7858f0af1d627eba3b4a61be7",
    ),
    ("operon-spatial", "1.0.0", "spatial.agreement"): (
        "a02f5fa0cf8b51e734af4d6053fc102591a68653b03ecf451f2ff8c063913712",
        "7066858df7c5c1e502f2c264f26987f74e1a018e8acf3e8b31fb7a8a1b02e87c",
    ),
    ("operon-spatial", "1.0.0", "spatial.neighbors"): (
        "978dbe4a1d7505f17e55ad2c23dea23ddf7ffb5145d40b76fa1aa9e3de65c24d",
        "728229f374de06818de1682c44e9572e794651e60e6d0a12bd962e2eda948108",
    ),
    ("operon-spatial", "1.0.0", "spatial.normalize"): (
        "c2ee4f77e2c3b576d2f8c26090d5b3a4fbc9bccc23ef17b77b4a388101c0820a",
        "9a848f8b4877104eaf1951c3ad2a39276d8a1dbf7130411eac23d53bd53de5ab",
    ),
    ("operon-spatial", "1.0.0", "spatial.partition"): (
        "41dfaafee0af331d2f55c9e14b61f9db6e35d889b893822a2cd22813e93bb86a",
        "7400476070bd594af0f970a0bfa9f36486b60113969dbe91095a14936ad59ab6",
    ),
    ("operon-spatial", "1.0.0", "spatial.smooth"): (
        "562f4b8d026b61b893907cda5e53872f6fe40241fa19bb84dd62594a0529c234",
        "1b2dfcd10f8f34cf1286e1c8b276884512741ec6a5c8cba169a91f66733a5ea5",
    ),
    ("operon-seed", "2.4.1", "operon-seed.describe"): (
        "22f61bf3bac99c31469b61c3e87f69923add3914ca811810cc215ad5de33fad4",
        "23d624ae68dce5182c6efe52db20edb5bf9e26885c058fcaa71de985a776e16f",
    ),
    ("operon-seed", "2.4.1", "operon-seed.impute"): (
        "47348bcf6787d305dae49857eaa0e281a48112c93c3cad786fc323ea57815e16",
        "aedf24a95311b9fb5670039037e099b030a8960515d9404a82804d61eb83fe05",
    ),
    ("operon-seed", "2.4.1", "operon-seed.log_transform"): (
        "8a9eaee47942ca2bc07cce911bdd9cf78d48bd13f270323ff027e42ab5f1af71",
        "2aa32e8d2c0003e9cfa02d5f0ccadd3582e255481590dc70a5fb9cd1e4745921",
    ),
    ("operon-seed", "2.4.1", "operon-seed.min_max_scale"): (
        "bcfdbb91d0f6fd232f8f81ceec45dad78779fcd9f73f73e5c0f9ba5bdd893e92",
        "9e87169922c06d6423ceb7aea3fb127cd97e2374b7ed1956b2fb4629957726c4",
    ),
    ("operon-seed", "2.4.1", "operon-seed.missing"): (
        "a33d8236cc6f9e3533c96cc5e3414f8c023168151559e603ad947ffdf9043785",
        "71e5e990a1c4d882d1ba65550c98bf34e6164cd8f321ddbd19a41690699c996a",
    ),
    ("operon-seed", "2.4.1", "operon-seed.rank_transform"): (
        "23a55e367ec5127e78dc7d7d9d1d2da530a3ad12c3603060afff56b320c4506a",
        "eecc5a4b1a86be428b537b6087409bede6cab98476504457a8bdcd922d0ebf3f",
    ),
    ("operon-seed", "2.4.1", "operon-seed.read_table"): (
        "b85c7d4a0e6df6824313c6100252e62a1ef3269040bd7706de20de42515fb879",
        "8fa7f3103855179cd266c799dcdb33932bbe452d032f3a45271393a42a2a4660",
    ),
    ("operon-seed", "2.4.1", "operon-seed.robust_scale"): (
        "90f9b6dc6912f77a5bd7bbc19a020bdcd61950b54c059a80a5e5b178d4d3d0af",
        "feea35dc5bfbf51f7038156b6f3ea34ded65b6eb5825ae48c351091173856a5a",
    ),
    ("operon-seed", "2.4.1", "operon-seed.scale_features"): (
        "d3145c203020bffefc03de501974d9ff844e24bc150187aadebab7407d413681",
        "5ae45c28378b288a3b7ea055d78764b207bf7a8009ff0f49b7064b3cd350734f",
    ),
    ("operon-seed", "2.4.1", "operon-seed.softmax"): (
        "613bda261ba10babecf139f6dc227fefe00bcd625ae92f2fc45172f7a17be2bd",
        "4a40ac28c728bc1c370320c2921e2b01be1b7b149ec64e32b94efc4898b59c73",
    ),
    ("operon-seed", "2.4.1", "operon-seed.to_csv"): (
        "e49e908132fc345c35f93d9336bbc04374cf11e046e2e1909018fa7d820b44fa",
        "509de3c5c42d9fe35c11eb16772086f5a314439425a9b6d6e6004796f4987e82",
    ),
    ("operon-seed", "2.4.1", "operon-seed.transpose"): (
        "99a065ec94b0347f7f84c5a78711082ae77aa63a247d21f064e9e1559df9c25f",
        "de1923151c85125cb24e234c4ee564d47a7c5218872b806f887daddd40fcc9ba",
    ),
    ("operon-seed", "2.4.1", "operon-seed.winsorize"): (
        "dabc298ee1cfd159c56633004c47c3aca171746745d185de3b84c429759d1c67",
        "d47556644cf32e77cc1ff789b2007f90dca1ef01a4f190184da8bf93f6d61bce",
    ),
    ("operon-seed", "2.4.1", "operon-seed.zscore"): (
        "a6eb572dc2dbabd789c67e6377c981b73c79e2a7b5ff848ea10a097284d5af8f",
        "a65e43ea957cd91076d4a46664b551a0c7fc154c9a97dc7e6990a87361fe7684",
    ),
    ("operon-seed", "2.4.0", "operon-seed.describe"): (
        "a3d4c67e9c028c1c99f995c02cacd2ec8a74875e6714ecfcab7ba4d4f2784196",
        "23d624ae68dce5182c6efe52db20edb5bf9e26885c058fcaa71de985a776e16f",
    ),
    ("operon-seed", "2.4.0", "operon-seed.impute"): (
        "12c2d84897333b436e60149caeb0f4fab625edf130caffc6dfac621e269bae53",
        "aedf24a95311b9fb5670039037e099b030a8960515d9404a82804d61eb83fe05",
    ),
    ("operon-seed", "2.4.0", "operon-seed.log_transform"): (
        "9ae9d17101440b2fb2f704950206ae46f0abca548c29a7601829b3670fb73a5b",
        "2aa32e8d2c0003e9cfa02d5f0ccadd3582e255481590dc70a5fb9cd1e4745921",
    ),
    ("operon-seed", "2.4.0", "operon-seed.min_max_scale"): (
        "7f31189b95c1e06e5a15b841d5684f774a09f6d1fceaa9331bf5eb9061c2b0f6",
        "9e87169922c06d6423ceb7aea3fb127cd97e2374b7ed1956b2fb4629957726c4",
    ),
    ("operon-seed", "2.4.0", "operon-seed.missing"): (
        "eb2be229e64715ee95b21d57e2492c779b034f95fc1020803dd126ee56b0e058",
        "71e5e990a1c4d882d1ba65550c98bf34e6164cd8f321ddbd19a41690699c996a",
    ),
    ("operon-seed", "2.4.0", "operon-seed.rank_transform"): (
        "2807e547eebc142d7e2c11457a3837516870b1e0fed8f498e58c95a041796d4f",
        "eecc5a4b1a86be428b537b6087409bede6cab98476504457a8bdcd922d0ebf3f",
    ),
    ("operon-seed", "2.4.0", "operon-seed.read_table"): (
        "844210ca7416d607eaf5c589e6977659dd47d72878f376d3c14f47681fa3bd02",
        "001e17fea774908cc7132bc00d041e79262838faa7a481f68ff798503c9f757e",
    ),
    ("operon-seed", "2.4.0", "operon-seed.robust_scale"): (
        "866d19c7c0466bf9552758be4bd9820af615c318cd8ea9ab81a5c92732b15715",
        "feea35dc5bfbf51f7038156b6f3ea34ded65b6eb5825ae48c351091173856a5a",
    ),
    ("operon-seed", "2.4.0", "operon-seed.scale_features"): (
        "23eb08427ce90f52cd06c79455f4959d2a56fbb608e3e9767b88bfaf9cebb37e",
        "5ae45c28378b288a3b7ea055d78764b207bf7a8009ff0f49b7064b3cd350734f",
    ),
    ("operon-seed", "2.4.0", "operon-seed.softmax"): (
        "b27c1d0dff53dd0b82ef397d02102f899cb28c67c9edb8f31ba397b64317be9d",
        "4a40ac28c728bc1c370320c2921e2b01be1b7b149ec64e32b94efc4898b59c73",
    ),
    ("operon-seed", "2.4.0", "operon-seed.to_csv"): (
        "d6eb0c56bdc40be78e2995e0ac49aadfa6ac878e49fe36bb0392fb463936ad76",
        "cb0eb2dc9b1a152bfa9d4fd44f95997e714bd36f13770722f66a50e8b6422a4f",
    ),
    ("operon-seed", "2.4.0", "operon-seed.transpose"): (
        "c1a204970226f6dac8d7d5f7f47acf9520df8446e316fc4221b14ff126b5a33c",
        "de1923151c85125cb24e234c4ee564d47a7c5218872b806f887daddd40fcc9ba",
    ),
    ("operon-seed", "2.4.0", "operon-seed.winsorize"): (
        "0ff9b8cc8aa5c23ad7bd6cd25b878fd96b888a4df546fdeb33ed2b70b5b4d3bf",
        "d47556644cf32e77cc1ff789b2007f90dca1ef01a4f190184da8bf93f6d61bce",
    ),
    ("operon-seed", "2.4.0", "operon-seed.zscore"): (
        "55f7181c001087ea79f6df0ace65694ceb6a2899cde56300f501faa9a747c8f9",
        "a65e43ea957cd91076d4a46664b551a0c7fc154c9a97dc7e6990a87361fe7684",
    ),
    ("operon-seed", "2.3.3", "operon-seed.describe"): (
        "65d106c6c25ea8837671c714c92e666631e211aa72f6ff40733dc16c88f648db",
        "23d624ae68dce5182c6efe52db20edb5bf9e26885c058fcaa71de985a776e16f",
    ),
    ("operon-seed", "2.3.3", "operon-seed.impute"): (
        "30a467ab8ddc984fe7d2b79399aedcaa148d8edf5e82e977c96903ea840d8d3c",
        "aedf24a95311b9fb5670039037e099b030a8960515d9404a82804d61eb83fe05",
    ),
    ("operon-seed", "2.3.3", "operon-seed.log_transform"): (
        "5302910883dab8378ee556cf251083891a96c947a1ac88af65d0d26784a92a7c",
        "2aa32e8d2c0003e9cfa02d5f0ccadd3582e255481590dc70a5fb9cd1e4745921",
    ),
    ("operon-seed", "2.3.3", "operon-seed.min_max_scale"): (
        "c0ae2db57ca094c71aee060ce6b71f29b9b6f923b3f19e11aa366183e3201af7",
        "9e87169922c06d6423ceb7aea3fb127cd97e2374b7ed1956b2fb4629957726c4",
    ),
    ("operon-seed", "2.3.3", "operon-seed.missing"): (
        "e813e661b15b7ee4cb0752945238c3db623befc9856a116f638e0846b7c01be4",
        "71e5e990a1c4d882d1ba65550c98bf34e6164cd8f321ddbd19a41690699c996a",
    ),
    ("operon-seed", "2.3.3", "operon-seed.rank_transform"): (
        "cf77a15c4491bdde1909ddcd9902afc32b438c6e974ba13dfb5ad87947284a29",
        "eecc5a4b1a86be428b537b6087409bede6cab98476504457a8bdcd922d0ebf3f",
    ),
    ("operon-seed", "2.3.3", "operon-seed.read_table"): (
        "31934fd2d2ed757796b7fbd8fde43f1690f9ed8c7baca3def8f814754f6e4cbe",
        "79216e94bbfe50784038ac71c7b6542181cfc0d8d410e3d0b3c1ebf3d5f29bb2",
    ),
    ("operon-seed", "2.3.3", "operon-seed.robust_scale"): (
        "72d0196dedfa4b38b5a8dc613b9e164d3bc7af19a268e39287395bd863e27514",
        "feea35dc5bfbf51f7038156b6f3ea34ded65b6eb5825ae48c351091173856a5a",
    ),
    ("operon-seed", "2.3.3", "operon-seed.scale_features"): (
        "5218bb1915ea6b13061cf0678763769b04b762d9d41c27d5aad6255b152330d5",
        "5ae45c28378b288a3b7ea055d78764b207bf7a8009ff0f49b7064b3cd350734f",
    ),
    ("operon-seed", "2.3.3", "operon-seed.softmax"): (
        "4df391ea57e79ca3b2d3008c3008a956cd6252840132ec7baa9f531757a67192",
        "4a40ac28c728bc1c370320c2921e2b01be1b7b149ec64e32b94efc4898b59c73",
    ),
    ("operon-seed", "2.3.3", "operon-seed.to_csv"): (
        "39410d8e18f9296803ce27ae2a635d825ff5d59fe195366220d7ddb010041071",
        "cb0eb2dc9b1a152bfa9d4fd44f95997e714bd36f13770722f66a50e8b6422a4f",
    ),
    ("operon-seed", "2.3.3", "operon-seed.transpose"): (
        "04b19bb082c2543a2f390bab309020b8b20dc895290a6c89469a14f632f7c013",
        "de1923151c85125cb24e234c4ee564d47a7c5218872b806f887daddd40fcc9ba",
    ),
    ("operon-seed", "2.3.3", "operon-seed.winsorize"): (
        "198e649611733673eb98409d4985b34c2b118b74b3e5859fcee5b2337642866b",
        "d47556644cf32e77cc1ff789b2007f90dca1ef01a4f190184da8bf93f6d61bce",
    ),
    ("operon-seed", "2.3.3", "operon-seed.zscore"): (
        "50b3bc5202cacb630ac0e4d492fba88df6807f5920c2c11fe11ac91843d6f4e3",
        "a65e43ea957cd91076d4a46664b551a0c7fc154c9a97dc7e6990a87361fe7684",
    ),
    ("operon-seed", "2.3.2", "operon-seed.describe"): (
        "a1797da9faed2759748835c1401dadb64428a6f90c85a14f41c6f43e095f1e95",
        "23d624ae68dce5182c6efe52db20edb5bf9e26885c058fcaa71de985a776e16f",
    ),
    ("operon-seed", "2.3.2", "operon-seed.impute"): (
        "1f9708c7381dfb68bbadf76de212e6dc0556e9df2ed824c12336da9349b80f01",
        "aedf24a95311b9fb5670039037e099b030a8960515d9404a82804d61eb83fe05",
    ),
    ("operon-seed", "2.3.2", "operon-seed.log_transform"): (
        "5b966aeab095e4d211db2200b21ba53209d73d6cd3b84abf810eacadca9790b4",
        "2aa32e8d2c0003e9cfa02d5f0ccadd3582e255481590dc70a5fb9cd1e4745921",
    ),
    ("operon-seed", "2.3.2", "operon-seed.min_max_scale"): (
        "8d6239a91f5ef96295240f4c277950187077ffb134b70f8b14d76da21e9c6aaa",
        "95131bc26d8534b2de6b12638d889f3b271785cb282378e59c02a0c41005f519",
    ),
    ("operon-seed", "2.3.2", "operon-seed.missing"): (
        "71fded30b66449b8c509e6678cbed6c4b44b38a478c76576768167ac54b2ea2f",
        "71e5e990a1c4d882d1ba65550c98bf34e6164cd8f321ddbd19a41690699c996a",
    ),
    ("operon-seed", "2.3.2", "operon-seed.rank_transform"): (
        "5df8106b9bd5875eef1023c94b5d87d4d50062e7a10515b876822f93f531734e",
        "eecc5a4b1a86be428b537b6087409bede6cab98476504457a8bdcd922d0ebf3f",
    ),
    ("operon-seed", "2.3.2", "operon-seed.read_table"): (
        "070f8a19c5114ceab5adb6e779d3f9faf22d2721cef06259143e144117328232",
        "79216e94bbfe50784038ac71c7b6542181cfc0d8d410e3d0b3c1ebf3d5f29bb2",
    ),
    ("operon-seed", "2.3.2", "operon-seed.robust_scale"): (
        "076ffef18da7fb9f8fa65c3680ea9e93973b457d0fc1ac641c20e2f81850d7e4",
        "feea35dc5bfbf51f7038156b6f3ea34ded65b6eb5825ae48c351091173856a5a",
    ),
    ("operon-seed", "2.3.2", "operon-seed.scale_features"): (
        "f33d2455efdbfd68e5233327175c6328c805cacd0501f6c383af45a945dc4265",
        "5ae45c28378b288a3b7ea055d78764b207bf7a8009ff0f49b7064b3cd350734f",
    ),
    ("operon-seed", "2.3.2", "operon-seed.softmax"): (
        "6564266ac10f367d77f2af1f731200cd2ecc4d3f55180e860ebb0c4e455ce2d5",
        "1bdfe92733d79d8046d51896a1f3173a5b8df48ed73f0ad711b776989ee76612",
    ),
    ("operon-seed", "2.3.2", "operon-seed.to_csv"): (
        "f19ff76bbf8d60d787f78774c04e6c215c17871964452e6a976301f712561281",
        "cb0eb2dc9b1a152bfa9d4fd44f95997e714bd36f13770722f66a50e8b6422a4f",
    ),
    ("operon-seed", "2.3.2", "operon-seed.transpose"): (
        "d7df5ecc4547ad1dc5d2634a789bd7d600024ccd16b86b5e3b257f28c644dbdc",
        "de1923151c85125cb24e234c4ee564d47a7c5218872b806f887daddd40fcc9ba",
    ),
    ("operon-seed", "2.3.2", "operon-seed.winsorize"): (
        "361f64ea399aec7c509339ec25fb647d10ccefb1e9e2ad2cb4ac729235b19515",
        "d47556644cf32e77cc1ff789b2007f90dca1ef01a4f190184da8bf93f6d61bce",
    ),
    ("operon-seed", "2.3.2", "operon-seed.zscore"): (
        "372d330ce168054974480d6540279d81e7aa2c7271bd613eac0e229076917807",
        "4983e2f5c5ccd8d4dcba3131af0d6889e473f6c8da188b0ef2423b014f22e591",
    ),
    ("operon-seed", "2.3.1", "operon-seed.describe"): (
        "c940a6c43a2dcc55630c6df0ff8b0f8e9c983b255d2cff9ccd302051d406190e",
        "23d624ae68dce5182c6efe52db20edb5bf9e26885c058fcaa71de985a776e16f",
    ),
    ("operon-seed", "2.3.1", "operon-seed.impute"): (
        "f48867a7566712240e983397007f9572e7425d9f9e59346bf929d9b99723f788",
        "aedf24a95311b9fb5670039037e099b030a8960515d9404a82804d61eb83fe05",
    ),
    ("operon-seed", "2.3.1", "operon-seed.log_transform"): (
        "c7761f10e414ac89b27f114112579658d1419282ab64d842842ecb06c53da8f8",
        "2aa32e8d2c0003e9cfa02d5f0ccadd3582e255481590dc70a5fb9cd1e4745921",
    ),
    ("operon-seed", "2.3.1", "operon-seed.min_max_scale"): (
        "84d13f6654edacb73d4cef82307ff58fdad1048db12b4f6ed61125c5d5e0d81e",
        "95131bc26d8534b2de6b12638d889f3b271785cb282378e59c02a0c41005f519",
    ),
    ("operon-seed", "2.3.1", "operon-seed.missing"): (
        "3073d373770a16f91f95d4ceab8e6960489d4618c052224225a5f71337f157c8",
        "71e5e990a1c4d882d1ba65550c98bf34e6164cd8f321ddbd19a41690699c996a",
    ),
    ("operon-seed", "2.3.1", "operon-seed.rank_transform"): (
        "e887b8276d43899832b707d407c94d42f30c88bc1939d1f81e73db4a5c615094",
        "eecc5a4b1a86be428b537b6087409bede6cab98476504457a8bdcd922d0ebf3f",
    ),
    ("operon-seed", "2.3.1", "operon-seed.read_table"): (
        "f3722ecf38093c6a1c500f1cd0b59000c965c02e113ec3abd441374cf0a764ad",
        "79216e94bbfe50784038ac71c7b6542181cfc0d8d410e3d0b3c1ebf3d5f29bb2",
    ),
    ("operon-seed", "2.3.1", "operon-seed.robust_scale"): (
        "afefa96e728dd9d95fc4a882aeb5bb2abc06da302f07cf5e4d654697a00fbeb5",
        "cf9c373ec94bb0a31c759792ae44141a49ee742ca5af9c91db13f003fb146ab8",
    ),
    ("operon-seed", "2.3.1", "operon-seed.scale_features"): (
        "de2c21bb43aa4dff8f840659d9fd7443aea91ddcd2da05febd11d64be5af62ba",
        "17851bba7f9fe4671ec0729f5a6098ab259bc72776641666b04ac3ae5241751a",
    ),
    ("operon-seed", "2.3.1", "operon-seed.softmax"): (
        "cd97a29ac6137a84ab3ed7642ea69812e5eb241b29a85d7010eee2c07b6c38ee",
        "daff7a10fec4e6d698438ba88a0e9668e8b5b38a8e96aba2444c6f7959b1ef7a",
    ),
    ("operon-seed", "2.3.1", "operon-seed.to_csv"): (
        "d1fa41f61f928f95df8b936796b245e1d4099020073072853415fbc55ab74298",
        "cb0eb2dc9b1a152bfa9d4fd44f95997e714bd36f13770722f66a50e8b6422a4f",
    ),
    ("operon-seed", "2.3.1", "operon-seed.transpose"): (
        "2400583a7ecf0c3e1fc6d9b492b7c485c3d4011cdb2443533fd2d6d118deedbe",
        "de1923151c85125cb24e234c4ee564d47a7c5218872b806f887daddd40fcc9ba",
    ),
    ("operon-seed", "2.3.1", "operon-seed.winsorize"): (
        "3c178a02d9dae18400a85f4561185bc8d57f734e9126d0f87fdcc617ee9e3082",
        "d47556644cf32e77cc1ff789b2007f90dca1ef01a4f190184da8bf93f6d61bce",
    ),
    ("operon-seed", "2.3.1", "operon-seed.zscore"): (
        "0bce2d92dd36167e8c1a0c04ce820679aeca44ca6ee7ba93adf072c22aab20fa",
        "06114a2b81e985d782277de889cc92897006d6761619fac55111b2afef4978f2",
    ),
    ("operon-seed", "2.3.0", "operon-seed.describe"): (
        "c9a4638a6f1850192273bfa760f2b4854fe84ebb5e1dcdd83d4f61031cacafec",
        "6b40eb7a9161287095ac352df051847354a474ac0cad56272cb618d533f2157b",
    ),
    ("operon-seed", "2.3.0", "operon-seed.impute"): (
        "b0f8834c066bf52d391b30365b5c1ba4387c8e523a8e27e3889db612be59a897",
        "aedf24a95311b9fb5670039037e099b030a8960515d9404a82804d61eb83fe05",
    ),
    ("operon-seed", "2.3.0", "operon-seed.log_transform"): (
        "901214b9cfc8c894ac2828c43ee1bb03ece54094913085b9dfddab518fa231e6",
        "95c64a79d9298d2248d4ce449bb40184e1b8cface49c89ce678a7bdbdba2dd6a",
    ),
    ("operon-seed", "2.3.0", "operon-seed.min_max_scale"): (
        "d3514d351e2588899c57a663ca0db0a37000f1372dbbe12a2e81cb4cbdad7cc2",
        "95131bc26d8534b2de6b12638d889f3b271785cb282378e59c02a0c41005f519",
    ),
    ("operon-seed", "2.3.0", "operon-seed.missing"): (
        "9732f52c02dfa1c0877cabed06a3dd06e3da7b619ea563ca6f3157be75626e06",
        "71e5e990a1c4d882d1ba65550c98bf34e6164cd8f321ddbd19a41690699c996a",
    ),
    ("operon-seed", "2.3.0", "operon-seed.rank_transform"): (
        "14c568c2be2bb5935ded286dc08f4ede2436f2398d1a1087ebd62bc10469a1b4",
        "9feb111c8bab138682fbfcf85f1858cb6dfa20080cd504a0e4bcb5c7fe659b1b",
    ),
    ("operon-seed", "2.3.0", "operon-seed.read_table"): (
        "c3136c5743d3a280550996c0bfb2084c7a547bb01cb4e13a5fff78a82e4aeb8a",
        "79216e94bbfe50784038ac71c7b6542181cfc0d8d410e3d0b3c1ebf3d5f29bb2",
    ),
    ("operon-seed", "2.3.0", "operon-seed.robust_scale"): (
        "53e7651b7b19d7915150aab718e34568b27dcb10f64505dcfe6e642a12de842b",
        "cf9c373ec94bb0a31c759792ae44141a49ee742ca5af9c91db13f003fb146ab8",
    ),
    ("operon-seed", "2.3.0", "operon-seed.scale_features"): (
        "eae1c0fc882bfe2230c0b734aefff2fd818be0becba9ddd9f130e636755968f5",
        "17851bba7f9fe4671ec0729f5a6098ab259bc72776641666b04ac3ae5241751a",
    ),
    ("operon-seed", "2.3.0", "operon-seed.softmax"): (
        "d5f8ebdb1d2cacd19aaa2f480fae26f23ecf8ad59c4eb0cc6462968765444372",
        "daff7a10fec4e6d698438ba88a0e9668e8b5b38a8e96aba2444c6f7959b1ef7a",
    ),
    ("operon-seed", "2.3.0", "operon-seed.to_csv"): (
        "99de259a9bdf7fb5b53444aa80d4e785c4bcf9fbe610ed6b972f5cb3f94d46b5",
        "cb0eb2dc9b1a152bfa9d4fd44f95997e714bd36f13770722f66a50e8b6422a4f",
    ),
    ("operon-seed", "2.3.0", "operon-seed.transpose"): (
        "e677d0cd594b883d8db5b969c93bbebb5f58010a8e9777e48533ccb4c051ded8",
        "de1923151c85125cb24e234c4ee564d47a7c5218872b806f887daddd40fcc9ba",
    ),
    ("operon-seed", "2.3.0", "operon-seed.winsorize"): (
        "21a64fe6138aeb388f63d980608bbb4a63da7445ff1b2e0ca560b4df82a4ca26",
        "6c7b5fed9577b3bccec4aadeb624c15ee2072f4e03fcb667ae949cd9981326d6",
    ),
    ("operon-seed", "2.3.0", "operon-seed.zscore"): (
        "75dfca31319cf5927cdbafc609da64baf91d617ac70f0ae73c2c6927abfe9733",
        "06114a2b81e985d782277de889cc92897006d6761619fac55111b2afef4978f2",
    ),
    ("operon-seed", "2.2.0", "operon-seed.describe"): (
        "656e165b41fe053aa74880e861510b89220d23b2fe0c526477d758a7df8b886e",
        "6b40eb7a9161287095ac352df051847354a474ac0cad56272cb618d533f2157b",
    ),
    ("operon-seed", "2.2.0", "operon-seed.impute"): (
        "0c724e4256d6296dedd9dba4262abb2c27858e9064e6e1f4b9e797591dbf995c",
        "aedf24a95311b9fb5670039037e099b030a8960515d9404a82804d61eb83fe05",
    ),
    ("operon-seed", "2.2.0", "operon-seed.log_transform"): (
        "d59eafc683a43cce0df3c8e0860d7d12236fcd7cff97e48975d533c4474129d8",
        "95c64a79d9298d2248d4ce449bb40184e1b8cface49c89ce678a7bdbdba2dd6a",
    ),
    ("operon-seed", "2.2.0", "operon-seed.min_max_scale"): (
        "38db3a90a186fc655c6fac37dc2f6ceb7308845cc2f08313bda3d5858a1aa744",
        "95131bc26d8534b2de6b12638d889f3b271785cb282378e59c02a0c41005f519",
    ),
    ("operon-seed", "2.2.0", "operon-seed.missing"): (
        "5582035542352c666604e014e83cf0801e3d1d07333808d9853dab4da67a186d",
        "71e5e990a1c4d882d1ba65550c98bf34e6164cd8f321ddbd19a41690699c996a",
    ),
    ("operon-seed", "2.2.0", "operon-seed.rank_transform"): (
        "d01600054a38c56cfd4005b9aab0483426ccf4c564cbecbb67d54961de67c122",
        "9feb111c8bab138682fbfcf85f1858cb6dfa20080cd504a0e4bcb5c7fe659b1b",
    ),
    ("operon-seed", "2.2.0", "operon-seed.read_table"): (
        "805d08e7bc7c4c603c617a350000c46a3b89bef5f59d3c9abf256e29806c72db",
        "7b26621780d680fa2dc59ed54c0d18741d94020ff90ab4786ec45ebed06353d8",
    ),
    ("operon-seed", "2.2.0", "operon-seed.robust_scale"): (
        "c3e13d0d97beba503c60852c998241334facbaee115f0eaaf68d06082e7815b4",
        "cf9c373ec94bb0a31c759792ae44141a49ee742ca5af9c91db13f003fb146ab8",
    ),
    ("operon-seed", "2.2.0", "operon-seed.scale_features"): (
        "bde1a1f41f47acb78174d1864f273906d8564ff10aac6679cdc9f1f528799543",
        "17851bba7f9fe4671ec0729f5a6098ab259bc72776641666b04ac3ae5241751a",
    ),
    ("operon-seed", "2.2.0", "operon-seed.softmax"): (
        "c38cc97e86e89e301f15b7f0b71a7b49101df02a6aa84559539b646bf8e7fd29",
        "daff7a10fec4e6d698438ba88a0e9668e8b5b38a8e96aba2444c6f7959b1ef7a",
    ),
    ("operon-seed", "2.2.0", "operon-seed.to_csv"): (
        "0e7a5d1a36915823e99bf9934ed029b225fe84253f595abf5f8edfe6d7592f00",
        "1bbc6bfb57d13e0e83d1b54ef4c0e67b6874a58db3b61e9c6c6869a5ee55f79e",
    ),
    ("operon-seed", "2.2.0", "operon-seed.transpose"): (
        "5a8e649159e702213e2d5a09dcb1e273ee778feac1bf36839a6ab69e70436995",
        "de1923151c85125cb24e234c4ee564d47a7c5218872b806f887daddd40fcc9ba",
    ),
    ("operon-seed", "2.2.0", "operon-seed.winsorize"): (
        "5856280ab5c6648c6ea7aacbbc2e3eeef601a1bdc76fd825be2e84bd8b63ed5b",
        "6c7b5fed9577b3bccec4aadeb624c15ee2072f4e03fcb667ae949cd9981326d6",
    ),
    ("operon-seed", "2.2.0", "operon-seed.zscore"): (
        "0aeae6b5d813d0d6c2ef78b2006acce5144898ac3499eaac2589030172507864",
        "06114a2b81e985d782277de889cc92897006d6761619fac55111b2afef4978f2",
    ),
    ("operon-seed", "2.1.0", "operon-seed.describe"): (
        "983082fe19b5c88a7fa70a9fb800227acd5cc1b02754c508d649c9039d2d7eb0",
        "6b40eb7a9161287095ac352df051847354a474ac0cad56272cb618d533f2157b",
    ),
    ("operon-seed", "2.1.0", "operon-seed.log_transform"): (
        "6218cb1920492f050920806d5d0ab45d5ff993d3448eb1b7b767d861454a15d4",
        "95c64a79d9298d2248d4ce449bb40184e1b8cface49c89ce678a7bdbdba2dd6a",
    ),
    ("operon-seed", "2.1.0", "operon-seed.missing"): (
        "be7d3bd5286b32f67faac965a93c4bba94f7fc4bb5abfe872b700d14de44f0e6",
        "71e5e990a1c4d882d1ba65550c98bf34e6164cd8f321ddbd19a41690699c996a",
    ),
    ("operon-seed", "2.1.0", "operon-seed.rank_transform"): (
        "9cdb126b3012878e4b18cb16225e708f6272220fc42235d55df4e9d983839ab5",
        "9feb111c8bab138682fbfcf85f1858cb6dfa20080cd504a0e4bcb5c7fe659b1b",
    ),
    ("operon-seed", "2.1.0", "operon-seed.read_table"): (
        "35656043d693ff5e2637e7d1651c07cf5828a1889e5c41a597b676c7a6c6cf6a",
        "7b26621780d680fa2dc59ed54c0d18741d94020ff90ab4786ec45ebed06353d8",
    ),
    ("operon-seed", "2.1.0", "operon-seed.robust_scale"): (
        "720dc60ed41cb7494134c56ebad60f3c0a4eeb385b544b348b7fa4e1eb5b65be",
        "cf9c373ec94bb0a31c759792ae44141a49ee742ca5af9c91db13f003fb146ab8",
    ),
    ("operon-seed", "2.1.0", "operon-seed.scale_features"): (
        "765a5ce681d5b102523726abebcf927719fc299088634cc51b172e0e8d3b37ab",
        "17851bba7f9fe4671ec0729f5a6098ab259bc72776641666b04ac3ae5241751a",
    ),
    ("operon-seed", "2.1.0", "operon-seed.to_csv"): (
        "4c977d49bdad80bae1225c36a5e32d083f27f60c11df563d409a6248c3fa0a06",
        "1bbc6bfb57d13e0e83d1b54ef4c0e67b6874a58db3b61e9c6c6869a5ee55f79e",
    ),
    ("operon-seed", "2.1.0", "operon-seed.transpose"): (
        "2dd18c07b4b5e2d2bdbd290a81b8204bda95f21a760b28dba840edb89239c539",
        "de1923151c85125cb24e234c4ee564d47a7c5218872b806f887daddd40fcc9ba",
    ),
    ("operon-seed", "2.1.0", "operon-seed.winsorize"): (
        "839e01d01954f459ce825be8966129475494b86d6d92aa65a22d54a10c1ebe10",
        "6c7b5fed9577b3bccec4aadeb624c15ee2072f4e03fcb667ae949cd9981326d6",
    ),
    ("operon-seed", "2.1.0", "operon-seed.zscore"): (
        "d19d2019cbb6970893c7806d89124a19b3581c021a9bf946d2350f63c7ce0bd9",
        "06114a2b81e985d782277de889cc92897006d6761619fac55111b2afef4978f2",
    ),
    ("operon-seed", "2.0.3", "operon-seed.describe"): (
        "def1d06a234f71f0b17967709aeccde4c86898e39114cbcbde6c320a169efea2",
        "6b40eb7a9161287095ac352df051847354a474ac0cad56272cb618d533f2157b",
    ),
    ("operon-seed", "2.0.3", "operon-seed.log_transform"): (
        "ad1b0849259332487fd71d9e5a31ec730d9c3f440de32888f1fc0dbfc1e8d09f",
        "95c64a79d9298d2248d4ce449bb40184e1b8cface49c89ce678a7bdbdba2dd6a",
    ),
    ("operon-seed", "2.0.3", "operon-seed.missing"): (
        "c251140d5fc00699dc00fce872c872ee83960c8543dcfb9184ba1cbfa6547522",
        "71e5e990a1c4d882d1ba65550c98bf34e6164cd8f321ddbd19a41690699c996a",
    ),
    ("operon-seed", "2.0.3", "operon-seed.rank_transform"): (
        "153be9dc108a8a469d02eff3d37f128fc36f18bdd8132e7dc3fdc37c5b41f40f",
        "9feb111c8bab138682fbfcf85f1858cb6dfa20080cd504a0e4bcb5c7fe659b1b",
    ),
    ("operon-seed", "2.0.3", "operon-seed.read_table"): (
        "f4febcbb575c9c1efa8b5c961844b5057858ff9e39a6a069a2eece6e0194b389",
        "04a8fe42bf7d57d99481ca3bb476682be310d21ff1c02d2e04adf746d163f5e6",
    ),
    ("operon-seed", "2.0.3", "operon-seed.robust_scale"): (
        "cd9cf97819afae080534f4b2e37a2153cd53b55b2980b6f34a4f9ed31bb1ea86",
        "cf9c373ec94bb0a31c759792ae44141a49ee742ca5af9c91db13f003fb146ab8",
    ),
    ("operon-seed", "2.0.3", "operon-seed.scale_features"): (
        "cbbd6d2cee7609359e2f232a5f1c277ca960b06f8e9da0bccbf94f7caccbc726",
        "17851bba7f9fe4671ec0729f5a6098ab259bc72776641666b04ac3ae5241751a",
    ),
    ("operon-seed", "2.0.3", "operon-seed.to_csv"): (
        "d2176811b9c9bcb93340d3b90da22e80d20f58e1c9c25d8b57140c29cf0a5750",
        "1bbc6bfb57d13e0e83d1b54ef4c0e67b6874a58db3b61e9c6c6869a5ee55f79e",
    ),
    ("operon-seed", "2.0.3", "operon-seed.transpose"): (
        "fe29b500528db0f795fbf7df7c1798a9885390dd4f31a8d26318c4b1f8eaad60",
        "de1923151c85125cb24e234c4ee564d47a7c5218872b806f887daddd40fcc9ba",
    ),
    ("operon-seed", "2.0.3", "operon-seed.winsorize"): (
        "3182ebef245e093c599e2f78e686e37e5c5bd81ed442ff5d487625c2e4d0bffa",
        "6c7b5fed9577b3bccec4aadeb624c15ee2072f4e03fcb667ae949cd9981326d6",
    ),
    ("operon-seed", "2.0.3", "operon-seed.zscore"): (
        "f861e4fe2df8fc4d2652cdd4db9b17a4d9c25fba1d4cf24cc2229d089087080b",
        "06114a2b81e985d782277de889cc92897006d6761619fac55111b2afef4978f2",
    ),
    ("operon-seed", "2.0.2", "operon-seed.describe"): (
        "dc66c0276a0e099150788540f9115b63460567b66cb6c7dd7125670feb938fd1",
        "6b40eb7a9161287095ac352df051847354a474ac0cad56272cb618d533f2157b",
    ),
    ("operon-seed", "2.0.2", "operon-seed.log_transform"): (
        "f935b70c0f2939fa8da0a070a559e2174843c466caed19f52b87188c69612261",
        "95c64a79d9298d2248d4ce449bb40184e1b8cface49c89ce678a7bdbdba2dd6a",
    ),
    ("operon-seed", "2.0.2", "operon-seed.missing"): (
        "1e44470f26545688a0c05291806e8c4a5b5fb1b4dd696e3d8c95ea2eb86fc0d8",
        "71e5e990a1c4d882d1ba65550c98bf34e6164cd8f321ddbd19a41690699c996a",
    ),
    ("operon-seed", "2.0.2", "operon-seed.rank_transform"): (
        "10fb7a82053f5f519bece573b4232140a2f07b897131ccaf3d27f100ab5184c9",
        "9feb111c8bab138682fbfcf85f1858cb6dfa20080cd504a0e4bcb5c7fe659b1b",
    ),
    ("operon-seed", "2.0.2", "operon-seed.read_table"): (
        "7dddc7464a5f69b490b5eb4048266b96d69664f611a4d0b5a552f2a86b4d0ad6",
        "04a8fe42bf7d57d99481ca3bb476682be310d21ff1c02d2e04adf746d163f5e6",
    ),
    ("operon-seed", "2.0.2", "operon-seed.robust_scale"): (
        "b2b253518386102acaf712ceb188404db4411f5ac5f91130c6a7d4ee538a0b18",
        "5d7851015ea0a8610d611838a38c939d4d6e6542e1a59401aec96b0510364678",
    ),
    ("operon-seed", "2.0.2", "operon-seed.scale_features"): (
        "cd5d9f5cd2141a371be453a14737c718170da71f16061952b624a9de05c2539e",
        "3575e414012b60008492d4e02ba7e08c0c473b343593278a15ad2f3ff13e086b",
    ),
    ("operon-seed", "2.0.2", "operon-seed.to_csv"): (
        "5764e61bbf5ecc060af6cdf2d736ba2e40b01b85fb9cc0685d09b9fbced58cd3",
        "1bbc6bfb57d13e0e83d1b54ef4c0e67b6874a58db3b61e9c6c6869a5ee55f79e",
    ),
    ("operon-seed", "2.0.2", "operon-seed.transpose"): (
        "6aaeafd4653bbdc6700fdeec16166736085c619bd99e3430bfa9cb51876dccc7",
        "de1923151c85125cb24e234c4ee564d47a7c5218872b806f887daddd40fcc9ba",
    ),
    ("operon-seed", "2.0.2", "operon-seed.winsorize"): (
        "7e3c6837cdf8d93cfbbaceb573753f0a7abd66f0a492a3d89fcbba4c89fe116f",
        "6c7b5fed9577b3bccec4aadeb624c15ee2072f4e03fcb667ae949cd9981326d6",
    ),
    ("operon-seed", "2.0.2", "operon-seed.zscore"): (
        "0d509c1a9990db7f42745dca4fd9dad2de2108c19384df430ec8b86fa9998e3b",
        "8b3a406a9a8b4eb15ccf9d061f38953b8c5e99890ee956356c4598a726780194",
    ),
    ("operon-seed", "2.0.1", "operon-seed.describe"): (
        "842a2306008ae40e91afeef774123d367143d048f2b823b8baead4dfad53114b",
        "6b40eb7a9161287095ac352df051847354a474ac0cad56272cb618d533f2157b",
    ),
    ("operon-seed", "2.0.1", "operon-seed.log_transform"): (
        "ab1bbdc815bb0e6c1e779b47d1b3a35d164b17e72183aef1ba84298302d719d9",
        "95c64a79d9298d2248d4ce449bb40184e1b8cface49c89ce678a7bdbdba2dd6a",
    ),
    ("operon-seed", "2.0.1", "operon-seed.missing"): (
        "6ae7b8aaed435fd6e59732d8aaaf1759ea678870695a378209d79b48bd127134",
        "71e5e990a1c4d882d1ba65550c98bf34e6164cd8f321ddbd19a41690699c996a",
    ),
    ("operon-seed", "2.0.1", "operon-seed.rank_transform"): (
        "81669b5a0b9fc788129e453f4a0bb5d1e6ce06b3ad3906a64953762b0021766e",
        "9feb111c8bab138682fbfcf85f1858cb6dfa20080cd504a0e4bcb5c7fe659b1b",
    ),
    ("operon-seed", "2.0.1", "operon-seed.read_table"): (
        "bbbc19da112fb8600127ab4d45e36bc3b2dbedd83834307004709467744eae06",
        "ccd596ffe861ba6fc189a99e1455e56bc646ff43f7fad2952b7e29c7fe318e44",
    ),
    ("operon-seed", "2.0.1", "operon-seed.robust_scale"): (
        "5d527e23c3bcc6d1e23abe6db8576d445b41ae934ac3235d4b92c10a6146cd13",
        "5d7851015ea0a8610d611838a38c939d4d6e6542e1a59401aec96b0510364678",
    ),
    ("operon-seed", "2.0.1", "operon-seed.scale_features"): (
        "c3e0e07d0e18b30ae5bb860370c49736075d74d220c4853cff7c44c1eb49e443",
        "3575e414012b60008492d4e02ba7e08c0c473b343593278a15ad2f3ff13e086b",
    ),
    ("operon-seed", "2.0.1", "operon-seed.to_csv"): (
        "b977cbc9ce95714493da7e263f370b1e9e440a5bab5c231b216f85593788753b",
        "1bbc6bfb57d13e0e83d1b54ef4c0e67b6874a58db3b61e9c6c6869a5ee55f79e",
    ),
    ("operon-seed", "2.0.1", "operon-seed.transpose"): (
        "d17ac772539978446782625dce305044225c03e7e673ce7ffecaebcabfdc993c",
        "de1923151c85125cb24e234c4ee564d47a7c5218872b806f887daddd40fcc9ba",
    ),
    ("operon-seed", "2.0.1", "operon-seed.winsorize"): (
        "2a70deac0df79e6e5836136479f1eeb7bacb91afb27e8d82ed5679f6a59eefad",
        "6c7b5fed9577b3bccec4aadeb624c15ee2072f4e03fcb667ae949cd9981326d6",
    ),
    ("operon-seed", "2.0.1", "operon-seed.zscore"): (
        "41bddaa87c336aac4359e811c0dfc09e93d64e562ad3dde74847946313ba06b3",
        "8b3a406a9a8b4eb15ccf9d061f38953b8c5e99890ee956356c4598a726780194",
    ),
    ("operon-seed", "2.0.0", "operon-seed.describe"): (
        "5c97588dd485c93f2293653cf4d8d996a1c4b19003533aa7af44c0e482282aff",
        "6b40eb7a9161287095ac352df051847354a474ac0cad56272cb618d533f2157b",
    ),
    ("operon-seed", "2.0.0", "operon-seed.log_transform"): (
        "74fdcb017dcfe4f6d300f1ecc9742865f55663701854e0f7b34a6a95496d57a2",
        "5fa7d3ae898535f4206bdba524697a57ad7ec6c8fd1841aea92f0234156b12b3",
    ),
    ("operon-seed", "2.0.0", "operon-seed.missing"): (
        "9d6765f4ccf969ccf0f4fd988543f47101716d23acc893c7d3945ac28ee43496",
        "71e5e990a1c4d882d1ba65550c98bf34e6164cd8f321ddbd19a41690699c996a",
    ),
    ("operon-seed", "2.0.0", "operon-seed.rank_transform"): (
        "85b00b015d6cdc1300c72e6a9adfdca330c0f27f1afb04104f382a1cf4bcc78f",
        "9feb111c8bab138682fbfcf85f1858cb6dfa20080cd504a0e4bcb5c7fe659b1b",
    ),
    ("operon-seed", "2.0.0", "operon-seed.read_table"): (
        "9da066abec50e2a469ad0adc36e5765b225569eed8189f1d141d2ee846596182",
        "ccd596ffe861ba6fc189a99e1455e56bc646ff43f7fad2952b7e29c7fe318e44",
    ),
    ("operon-seed", "2.0.0", "operon-seed.robust_scale"): (
        "86c3a7e178be6c8f66a5f2fe74183252bf77afdcb8b6ca08c7ab0ac93c87b134",
        "5d7851015ea0a8610d611838a38c939d4d6e6542e1a59401aec96b0510364678",
    ),
    ("operon-seed", "2.0.0", "operon-seed.scale_features"): (
        "65c7814432630a37f2c82a16a6d64d602c4facd1c5a6a6530eccfa64f0390eb9",
        "dc961e82565e10141820148a920dc45a110eaeb76613053c36ef8584f908889f",
    ),
    ("operon-seed", "2.0.0", "operon-seed.to_csv"): (
        "0da2745081871948cea08b97b09a871a3565cbc1f674a065a45ab7666698d103",
        "1bbc6bfb57d13e0e83d1b54ef4c0e67b6874a58db3b61e9c6c6869a5ee55f79e",
    ),
    ("operon-seed", "2.0.0", "operon-seed.transpose"): (
        "b8c3fe481df128e07e3ce8abfa96a8d6e954821b5264e6559c94657250ccf420",
        "0de807c60042b0a2cc125cf8d9f9de1531dd51a1f309cc425c4a8bbb7835cc27",
    ),
    ("operon-seed", "2.0.0", "operon-seed.winsorize"): (
        "6246d616815461231bfaa0bcdb58cf3512381488d4567f0b76642747002aedd6",
        "6c7b5fed9577b3bccec4aadeb624c15ee2072f4e03fcb667ae949cd9981326d6",
    ),
    ("operon-seed", "2.0.0", "operon-seed.zscore"): (
        "10bb288b88c768afe45921b7648ec4dc5ea2a746dd55f807920ee6cecdf97419",
        "8b3a406a9a8b4eb15ccf9d061f38953b8c5e99890ee956356c4598a726780194",
    ),
    ("tables", "1.1.0", "chart.bar"): (
        "60f11d9246d223bb42aff2af86ebd3bf4050464aa78eef98cba61f0d50d0268a",
        "e277968ddc914a6ad20c7632ed9fca0739e65a0df03a03e3ed1b30281694d8a0",
    ),
    ("tables", "1.1.0", "report.summary"): (
        "d32b1ddefc0d23199d6a4ddd87d8ced0b3ba7fbcd2e54a82bb258e79b1b90cad",
        "ebd08301bb060ac19310c25e4912d8db5726b782cea77a006acaaa475c8f5510",
    ),
    ("tables", "1.1.0", "table.group"): (
        "491ca1543626bccd2cc800d17678fddab94f9e3a1ba7bdf55c3c7260e4e1834d",
        "00bb09b98998fe5518d1158b3fa8de7771f605ec42b129b4e60a7e01a8f7e5fc",
    ),
    ("tables", "1.1.0", "table.m49_region"): (
        "5c2ebfbfae506442f23e07a2cee57ca78f0371f201fe8ddc6bdfeb223b92f277",
        "071c7f7e5ff37ef69a76f80c41dc866db84c2c2929b4857c1e41cb990cd1946a",
    ),
    ("tables", "1.0.2", "table.group"): (
        "2ff4170cd3bcbb3d678fdf1575318403cfc72cd97a471148ef9f1ed1fda08260",
        "0f32aa562480c808c4b7362dbd83cb1811d00497936e8a151a26e2b83cc2255c",
    ),
    ("tables", "1.0.2", "table.m49_region"): (
        "274ac3f1e3e4630d97350591075225a8ce41515b012a27ea9cf2d974b5fc2ead",
        "071c7f7e5ff37ef69a76f80c41dc866db84c2c2929b4857c1e41cb990cd1946a",
    ),
    ("tables", "1.0.2", "chart.bar"): (
        "ae1e288c18e7cc78382438444f56796731ed4f18abfd0cf2cb9261139a5efe4f",
        "9a64c317a4c8ed461873982dd2a6b3ac1a4d0de295eff6550d548b3a3565cb84",
    ),
    ("tables", "1.0.2", "report.summary"): (
        "c64ac6b45a6b1f26ea1b7925318393271de378aa3f7bb6373544ff24983969f7",
        "2cf3a0e016846f9abf281efde0d49beb98b0ea40c98ff9e017b84d81a90dc19a",
    ),
}
_TIMEOUT_SECONDS = 10
_Operators = dict[OperatorKey, tuple[dict, str]]


_APPROVED.update(_BEFORE_PORT_DIGESTS)
PUBLISHED_IDENTITIES = frozenset(_APPROVED)
_CHECKPOINT_FAILURES = frozenset((
    "step_failed", "step_timeout", "worker_interrupted", "cancelled", "compute_node_unavailable",
    "cancellation_check_failed", "cancellation_cleanup_failed", "cleanup_failed", "checkpoint_failed",
))


def _encode(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False,
                      separators=(",", ":")).encode("utf-8")


def _digest(value) -> str:
    return hashlib.sha256(_encode(value)).hexdigest()


def historical_bindings(graph: dict, operators: _Operators) -> bool:
    """Only previously published identities with a named output can have pre-Form records."""
    return bool(graph["outputs"]) and operators.keys() <= _BEFORE_PORT_DIGESTS.keys()


def missing_runtimes(operators: _Operators) -> list[OperatorKey]:
    """Only for reporting verified historical declarations (docs/protocol/capsule.md)."""
    return sorted(key for key, (metadata, _) in operators.items() if "python_runtime" not in metadata)


def has_approved_identity(key: OperatorKey) -> bool:
    """A reserved identity still requires the exact declaration and source in check_trusted."""
    return key in _APPROVED


def check_trusted(operators: _Operators, *, history=False) -> None:
    """Check the entire set before preparing any environment or running any source."""
    if not isinstance(operators, dict) or not operators:
        raise ValueError("expected frozen operators")
    for key, pair in operators.items():
        if not has_approved_identity(key) or type(pair) is not tuple or len(pair) != 2:
            raise ValueError(f"unapproved operator: {key!r}")
        metadata, source = pair
        (validate_structure if history else validate_declaration)(metadata)
        expected_metadata, expected_source = _APPROVED[key]
        if _identity(metadata) != key or _digest(metadata) != expected_metadata:
            raise ValueError(f"unapproved operator metadata: {key!r}")
        if type(source) is not str or hashlib.sha256(source.encode()).hexdigest() != expected_source:
            raise ValueError(f"unapproved operator source: {key!r}")


def _prepare(directory: Path, metadata: dict, data: Path | None = None) -> dict[str, str]:
    directory.mkdir(mode=0o700)
    assets = {item["id"]: item for item in metadata["assets"]}
    for key in metadata["environment"]:
        if data is None:
            raise ValueError("missing local asset library")
        item = assets[key]
        path = directory / item["mount"]
        try:
            with path.open("xb") as stream:
                blob_store.supply(data, item["selector"], stream)
            path.chmod(0o400)
        except blob_store.BlobStoreError as exc:
            raise ValueError(f"{key}: {exc.code}: {exc.message}") from exc
    env = {"HOME": str(directory), "TMPDIR": str(directory)}
    if sys.platform == "win32":
        # CPython 3.10 on Windows needs the system directory to initialize.
        import os

        if not os.environ.get("SystemRoot"):
            raise ValueError("Windows system directory unavailable")
        env["SystemRoot"] = os.environ["SystemRoot"]
    return env


def _wheels(metadata: dict) -> dict[str, str]:
    return {item["mount"]: item["selector"]["sha256"] for item in metadata.get("assets", ())
            if item["mount"].endswith(".whl")}


def _verify_environment(env, metadata, source, timeout):
    """Prepare and preflight one declared environment before any step."""
    from . import python_runtime, wheels

    version, modules, missing = python_runtime.prepare(metadata, env, source, timeout)
    imports = wheels.validate_environment(Path(env["HOME"]), _wheels(metadata), metadata["assets"], source,
                                          python_version=version, stdlib_names=modules, missing_stdlib=missing)
    python_runtime.verify_standard_imports(env, timeout, imports)
    return version


# Send the checked source in memory, not by reopening a mutable file. Only the
# connected inputs and declared parameters are passed to the operator function.
_WORKER = """
import json, os, sys
node = sys.argv[1] if len(sys.argv) > 1 else None
if node:
    if os.environ.get("SLURMD_NODENAME") != node:
        sys.exit(78)
    os.chdir(sys.argv[2])
    os.environ.clear()
    os.environ.update(HOME=sys.argv[2], TMPDIR=sys.argv[2])
elif os.name == "nt":
    os.chdir(os.environ["HOME"])
    os.environ.pop("SystemRoot", None)
request = json.loads(sys.stdin.buffer.read())
wanted = tuple(map(int, request["python_version"].split(".")))
def import_path(path):
    resolved = os.path.normcase(os.path.realpath(path))
    if os.name == "nt":
        prefix = os.sep * 2 + "?" + os.sep
        unc = prefix + "unc" + os.sep
        if resolved.startswith(unc):
            return os.sep * 2 + resolved[len(unc):]
        return resolved.removeprefix(prefix)
    return resolved

runtime = os.path.join(os.environ["HOME"], ".python")
binary = os.path.join(runtime, "python.exe" if os.name == "nt" else "bin/python3")
if (not sys.path or not sys.flags.isolated or not sys.flags.no_site or not sys.flags.dont_write_bytecode
        or sys.implementation.name != "cpython" or sys.version_info[:len(wanted)] != wanted
        or not os.path.samefile(sys.executable, binary) or not os.path.samefile(sys.base_prefix, runtime)
        or not os.path.samefile(sys.prefix, runtime)):
    sys.exit("Python runtime changed after preparation")
root = import_path(runtime)
for entry in sys.path:
    location = import_path(entry)
    if not os.path.isabs(entry) or os.path.commonpath([location, root]) != root:
        sys.exit("Unexpected Python import path")
    if {"site-packages", "dist-packages"} & set(os.path.relpath(location, root).lower().split(os.sep)):
        sys.exit("Unexpected Python package directory")
if "wheels" in request:
    import hashlib
    for mount, expected in request["wheels"].items():
        path = os.path.join(os.environ["HOME"], mount)
        with open(path, "rb") as stream:
            digest = hashlib.sha256()
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
            if digest.hexdigest() != expected:
                sys.exit("operator wheel changed after preparation")
        sys.path.append(path)
module = {"__name__": "frozen_operator"}
exec(compile(request["source"], "<frozen operator>", "exec"), module)
try:
    outputs = module["run"](request["inputs"], request["params"])
    if node:
        outputs = {"node": node, "outputs": outputs}
    sys.stdout.buffer.write(json.dumps(outputs, allow_nan=False).encode("utf-8"))
except ValueError as error:
    if node:
        sys.stdout.buffer.write(json.dumps({"node": node, "error": str(error)[:1024]}).encode("utf-8"))
        sys.exit(0)
    sys.stderr.buffer.write(str(error)[:1024].encode("utf-8"))
    sys.exit(1)
"""


def _unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate field in operator output")
    return fields


def _program(env: dict[str, str], metadata: dict) -> str:
    if not metadata.get("python_runtime"):
        raise ValueError("Missing mandatory python_runtime")
    from .python_runtime import executable

    return str(executable(Path(env["HOME"])))


def _run(env: dict[str, str], operator: tuple[dict, str], inputs: dict, params: dict, *, node=None) -> dict:
    metadata, source = operator
    request = {"source": source, "inputs": inputs, "params": params}
    if wheels := _wheels(metadata):
        request["wheels"] = wheels
    directory = env["HOME"]
    # CreateProcessW can reject a deep working directory before Python starts.
    # The isolated worker enters its private cache before reading the request.
    if sys.platform == "win32" and len(directory.encode("utf-16-le")) // 2 >= 259:
        directory = None
    program = _program(env, metadata)
    request["python_version"] = metadata["python_runtime"]["version"]
    command = [program, "-I", "-B", "-S", "-c", _WORKER]
    try:
        if node:
            command = nodes.srun_command([*command, node["name"], env["HOME"]], node["name"],
                                         partition=node.get("partition", "").removesuffix("*"), immediate=True)
            env = {**env, **nodes.scheduler_environment()}
        process = subprocess.run(
            command, env=env, cwd=directory, timeout=_TIMEOUT_SECONDS, capture_output=True,
            executable=program if sys.platform == "win32" and not node else None,
            input=_encode(request),
        )
    except (RuntimeError, OSError) as exc:
        if node:
            raise nodes.ComputeNodeError("Cannot launch the selected compute node") from exc
        raise
    if node:
        if process.returncode:
            raise nodes.ComputeNodeError("The selected compute node did not complete the dispatch")
        try:
            reply = json.loads(process.stdout, object_pairs_hook=_unique_fields)
        except ValueError as exc:
            raise nodes.ComputeNodeError("Invalid compute node response") from exc
        if not isinstance(reply, dict) or reply.get("node") != node["name"]:
            raise nodes.ComputeNodeError("Unexpected compute node identity")
        if reply.keys() == {"node", "error"} and isinstance(reply["error"], str):
            raise ValueError(reply["error"])
        if reply.keys() != {"node", "outputs"}:
            raise nodes.ComputeNodeError("Incomplete compute node response")
        return reply["outputs"]
    if process.returncode:
        detail = process.stderr[:4096].decode("utf-8", errors="replace").strip()
        raise ValueError(detail or f"operator exited with status {process.returncode}")
    return json.loads(process.stdout, object_pairs_hook=_unique_fields)


def _bindings(graph: dict, operators: _Operators, *, history=False) -> tuple[dict, list[OperatorKey]]:
    check_trusted(operators, history=history)
    declarations = {key: pair[0] for key, pair in operators.items()}
    if history and not historical_bindings(graph, operators):
        graph = inspect_form_graph(graph, declarations)
    else:
        graph = normalize(graph, declarations, history=history)
    keys = [_identity(node["operator"]) for node in graph["nodes"]]
    if set(keys) != operators.keys():
        raise ValueError("unexpected operator in frozen plan")
    return graph, keys


def _step(node: dict, key: OperatorKey) -> dict:
    metadata_hash, source_hash = _APPROVED[key]
    return {"id": node["id"], "operator": node["operator"], "status": "failed",
            "metadata_sha256": metadata_hash, "source_sha256": source_hash}


def interrupted_step(node: dict) -> dict:
    """An interrupted attempt has no outputs and is outside the reusable prefix."""
    return dict(_step(node, _identity(node["operator"])), status="interrupted")


def _validate_form(form):
    """Validate the numeric matrix ports both on execution and on record replay."""
    if not isinstance(form, dict) or form.keys() != {"dims", "labels", "data", "info", "axis_info"}:
        raise ValueError("expected a labeled matrix Form")
    dims, data, labels = form["dims"], form["data"], form["labels"]
    info, axes = form["info"], form["axis_info"]
    if (not isinstance(dims, list) or len(dims) != 2 or not all(isinstance(d, str) and d for d in dims)
            or dims[0] == dims[1] or not isinstance(labels, dict) or labels.keys() != set(dims)
            or not isinstance(info, dict) or info.get("missing_code", False) is not None
            or not isinstance(axes, dict) or not axes.keys() <= set(dims)):
        raise ValueError("invalid Form axes or metadata")
    if (not isinstance(data, list) or not data or not isinstance(data[0], list) or not data[0]
            or any(not isinstance(row, list) or len(row) != len(data[0]) for row in data)
            or any(x is not None and (type(x) not in (int, float) or not -sys.float_info.max <= x <= sys.float_info.max)
                   for row in data for x in row)):
        raise ValueError("expected rectangular numeric Form data")
    bound = set()
    for dim, size in zip(dims, (len(data), len(data[0])), strict=True):
        index, names = labels[dim], axes.get(dim, [])
        if (not isinstance(index, dict) or len(index) != size or not isinstance(names, list)
                or not all(isinstance(k, str) and type(v) is int for k, v in index.items())
                or set(index.values()) != set(range(size))):
            raise ValueError("invalid Form label positions")
        for name in names:
            if (not isinstance(name, str) or name in bound or not isinstance(info.get(name), list)
                    or len(info[name]) != size or any(isinstance(v, (dict, list)) for v in info[name])):
                raise ValueError("invalid Form axis annotation")
            bound.add(name)


def _validate_values(outputs: dict, declared: dict) -> None:
    for port, value in outputs.items():
        if declared[port] == "text" and not isinstance(value, str):
            raise ValueError(f"expected text on output {port}")
        if declared[port] == "form":
            _validate_form(value)


def port_digests(step: dict) -> dict:
    """Older records have every actual value and need no rewrite."""
    if "port_sha256" in step:
        return step["port_sha256"]
    return {port: _digest(value) for port, value in step["outputs"].items()}


def _complete(step: dict, outputs: dict, metadata: dict, values: dict) -> None:
    declared = metadata["outputs"]
    if not isinstance(outputs, dict) or outputs.keys() != declared.keys():
        raise ValueError("operator returned undeclared or missing outputs")
    _validate_values(outputs, declared)
    step.update(status="succeeded", outputs=outputs, outputs_sha256=_digest(outputs),
                port_sha256={name: _digest(value) for name, value in outputs.items()})
    values.update({f"{step['id']}.{port}": value for port, value in outputs.items() if declared[port] == "form"})


def _needed(graph: dict, completed: int, operators: _Operators) -> set[str]:
    """Keep the JSON log, writer files and exactly the live Forms at this boundary."""
    needed = {ref for node in graph["nodes"][completed:] for ref in node["inputs"].values()}
    for node in graph["nodes"][:completed]:
        declared = operators[_identity(node["operator"])][0]["outputs"]
        needed.update(f"{node['id']}.{port}" for port, kind in declared.items() if kind != "form")
    return needed


def _files(graph, operators):
    return writer_outputs(graph, {key: pair[0] for key, pair in operators.items()})


def _file_digests(result: dict) -> dict:
    # File hashes cover the exact UTF-8 bytes. Port hashes cover canonical JSON values.
    if not all(isinstance(value, str) for value in result.values()):
        raise ValueError("invalid writer output")
    return {name: hashlib.sha256(value.encode("utf-8")).hexdigest() for name, value in result.items()}


def _release(steps: list, values: dict, needed: set[str]) -> None:
    for step in steps:
        step["outputs"] = {port: value for port, value in step["outputs"].items()
                           if f"{step['id']}.{port}" in needed}
    for ref in values.keys() - needed:
        del values[ref]


def _check_step(step, node, key, declared, needed, *, legacy=False, final=None):
    """Check the frozen identity, exact retention boundary and every available value."""
    expected = _step(node, key)
    ports = {name for name in declared if needed is None or f"{node['id']}.{name}" in needed}
    if not isinstance(step, dict) or not isinstance(step.get("outputs"), dict) or step["outputs"].keys() != ports:
        raise ValueError("inconsistent run step outputs")
    actual = dict(step["outputs"])
    if final:
        for port in declared:
            ref = f"{node['id']}.{port}"
            if ref in final:
                if port in actual and _encode(actual[port]) != _encode(final[ref]):
                    raise ValueError("run result does not match step output")
                actual[port] = final[ref]
    _validate_values(actual, declared)
    hashes = step.get("port_sha256")
    if not legacy:
        if (not isinstance(hashes, dict) or hashes.keys() != declared.keys()
                or any(not isinstance(h, str) or not re.fullmatch(r"[0-9a-f]{64}", h) for h in hashes.values())
                or any(_digest(value) != hashes[name] for name, value in actual.items())):
            raise ValueError("inconsistent output port or result digest")
        expected["port_sha256"] = hashes
    combined = step.get("outputs_sha256")
    if (not isinstance(combined, str) or not re.fullmatch(r"[0-9a-f]{64}", combined)
            or (actual.keys() == declared.keys() and _digest(actual) != combined)):
        raise ValueError("inconsistent outputs digest")
    expected.update(status="succeeded", outputs=step["outputs"], outputs_sha256=combined)
    if step != expected:
        raise ValueError("inconsistent run step")


def _restore(reuse, graph, keys, operators, retain_forms):
    """A compact checkpoint can only be restored as one whole boundary."""
    if len(reuse) > len(keys):
        raise ValueError("too many reused steps")
    needed = _needed(graph, len(reuse), operators)
    restored = []
    if not all(isinstance(step, dict) and isinstance(step.get("outputs"), dict) for step in reuse):
        raise ValueError("invalid reused prefix")
    full = all(source["outputs"].keys() == operators[key][0]["outputs"].keys()
               for source, key in zip(reuse, keys))
    legacy = bool(reuse) and "port_sha256" not in reuse[0]
    if legacy and (not graph["outputs"] or not set(keys) <= _BEFORE_PORT_DIGESTS.keys()):
        raise ValueError("missing port digests")
    for index, source in enumerate(reuse):
        node, key = graph["nodes"][index], keys[index]
        declared = operators[key][0]["outputs"]
        _check_step(source, node, key, declared, None if full or retain_forms or legacy else needed, legacy=legacy)
        restored.append(dict(source, outputs=dict(source["outputs"]), port_sha256=port_digests(source)))
    return restored


def _connected(ports: dict, values: dict) -> dict:
    return {name: values[ref] for name, ref in ports.items()}


def _failure_message(error: Exception) -> str:
    # Run records can be returned to another workspace. Keep private cache paths local.
    if isinstance(error, OSError) and error.filename is not None:
        return error.strerror or "Cannot access run storage"
    return str(error)


def _cleanup(cache: tempfile.TemporaryDirectory) -> None:
    try:
        cache.cleanup()
    except PermissionError:
        # A process can briefly keep a file locked on Windows. Only retry this run's directory.
        if not Path(cache.name).is_dir():
            raise
        cache.cleanup()


def execute(graph: dict, inputs: dict[str, str], operators: _Operators, cache_parent: Path,
            *, data: Path | None = None, cancelled=None, reuse=(), checkpoint=None, on_placement=None,
            runtime_cache: Path | None = None, retain_forms: bool = False, sample=None) -> dict:
    """Execute an already verified plan. The caller owns admission and persistence."""
    if type(retain_forms) is not bool:
        raise ValueError("retain_forms must be a boolean")
    steps = []
    placement = {}
    code = "invalid_plan"
    cache = error = interrupted = None
    try:
        if not isinstance(operators, dict) or not isinstance(inputs, dict):
            raise ValueError("expected frozen operators and raw inputs")
        local_only = getattr(operators, "local_only", False)
        operators = operators.copy()
        graph, keys = _bindings(graph, operators)
        if inputs.keys() != graph["inputs"].keys() or not all(type(v) is str for v in inputs.values()):
            raise ValueError("raw inputs must match the declared text ports")
        values = {f"input.{key}": value for key, value in inputs.items()}

        code = "environment_failed"
        with timing.phase(sample, "assets_ns"):
            cache_parent.mkdir(parents=True, exist_ok=True)
            if runtime_cache is not None:
                # Only an exclusively created directory can be reclaimed by this lease.
                runtime_cache.mkdir(mode=0o700)
                try:
                    (cache_parent / ".runtime").touch(exist_ok=False)
                except OSError:
                    runtime_cache.rmdir()
                    raise
                cache_parent = runtime_cache
            cache = tempfile.TemporaryDirectory(dir=cache_parent, prefix="run-")
            environments = {
                key: _prepare(Path(cache.name).absolute() / str(index), metadata, data)
                for index, (key, (metadata, _)) in enumerate(operators.items())
            }
            for key, (metadata, source) in operators.items():
                _verify_environment(environments[key], metadata, source, _TIMEOUT_SECONDS)
        run_step = _run
        if data is not None and len(reuse) < len(keys) and not local_only:
            code = "compute_node_unavailable"
            programs = tuple(dict.fromkeys(_program(environments[key], metadata)
                                           for key, (metadata, _) in operators.items()))
            node = nodes.select_for_run(data, Path(cache.name).absolute(), programs)
            if node:
                placement = {"compute_node": node["name"], "compute_node_selection": "auto",
                             "compute_node_score": node["score"]}
                if on_placement:
                    on_placement(placement)
                run_step = partial(_run, node=node)
        if reuse:
            code = "resume_unavailable"
            restored = _restore(reuse, graph, keys, operators, retain_forms)
            for step, key in zip(restored, keys):
                declared = operators[key][0]["outputs"]
                values.update({f"{step['id']}.{port}": value for port, value in step["outputs"].items()
                               if declared[port] == "form"})
            steps.extend(restored)
            if not retain_forms:
                _release(steps, values, _needed(graph, len(steps), operators))
            code = "checkpoint_failed"
            if checkpoint is not None:
                checkpoint(steps, running=False)
        for index in range(len(steps), len(keys)):
            node, key = graph["nodes"][index], keys[index]
            code = "cancellation_check_failed"
            if cancelled is not None and cancelled():
                error = {"code": "cancelled", "message": "Cancelled before next step"}
                break
            code = "checkpoint_failed"
            if checkpoint is not None:
                checkpoint(steps, running=True)
            code = "step_failed"
            step = _step(node, key)
            steps.append(step)
            connected = _connected(node["inputs"], values)
            with timing.phase(sample, "compute_ns", node["id"]):
                outputs = run_step(environments[key], operators[key], connected, node["params"])
            del connected
            _complete(step, outputs, operators[key][0], values)
            del outputs
            if not retain_forms:
                _release(steps, values, _needed(graph, len(steps), operators))
            code = "checkpoint_failed"
            if checkpoint is not None:
                checkpoint(steps, running=False)
        else:
            outputs_by_node = {step["id"]: step["outputs"] for step in steps}
            result = {name: outputs_by_node[owner][port] for name, ref in _files(graph, operators).items()
                      for owner, port in [ref.split(".")]}
            result_hash = _digest(result)
            file_hashes = _file_digests(result)
    except nodes.ComputeNodeError as exc:
        if code == "step_failed":
            # Keep the attempt in the log but outside the reusable prefix.
            steps.pop()
            interrupted = interrupted_step(node)
        error = {"code": "compute_node_unavailable", "message": str(exc)}
    except subprocess.TimeoutExpired as exc:
        if code == "step_failed":
            error = {"code": "step_timeout", "message": f"operator exceeded {_TIMEOUT_SECONDS} seconds"}
        else:
            error = {"code": code, "message": f"operation exceeded {exc.timeout} seconds"}
    except (ValueError, OSError, RecursionError, subprocess.SubprocessError) as exc:
        error = {"code": code, "message": _failure_message(exc)}
        cause = exc.__cause__
        if (code == "environment_failed" and not steps and isinstance(cause, blob_store.BlobStoreError)
                and cause.code == "asset_not_found"):
            error["reason"] = cause.code
    finally:
        if cache is not None:
            try:
                with timing.phase(sample, "cleanup_ns"):
                    _cleanup(cache)
            except OSError as exc:
                # Keep the original failure and its step prefix verifiable even if cleanup also fails.
                if error is None:
                    error = {"code": "cleanup_failed", "message": _failure_message(exc)}
                else:
                    if error["code"] == "cancelled":
                        error["code"] = "cancellation_cleanup_failed"
                    error.pop("reason", None)
                    error["message"] += f". Cache cleanup failed: {_failure_message(exc)}"
    outcome = {"steps": steps, **placement}
    if interrupted is not None:
        outcome["interrupted_step"] = interrupted
    if retain_forms:
        outcome["retain_forms"] = True
    if error is not None:
        return {**outcome, "status": "failed", "error": error}
    return {**outcome, "status": "succeeded", "result": result, "result_sha256": result_hash,
            "file_sha256": file_hashes}


def checkpoint_digest(record: dict) -> str:
    """Recompute the chain head from the ordered outputs and their frozen identities."""
    head = _digest([record["capsule_id"], record["revision"], record["run_id"], record["checkpoint_scope"],
                    record.get("resume_from"), record.get("resume_sha256"), record.get("reused_steps", 0)])
    if record.get("retain_forms"):
        head = _digest([head, {"retain_forms": True}])
    placement = nodes.placement_fields(record)
    if placement:
        head = _digest([head, placement])
    for index, step in enumerate(record["steps"][:record["checkpoint_count"]], 1):
        head = _digest([head, index, step])
    return head


def _completed_count(record: dict, count: int) -> int:
    if not isinstance(record, dict) or not isinstance(record.get("steps"), list):
        raise ValueError("expected a run record with steps")
    fields = {"capsule_id", "revision", "run_id", "status", "steps"}
    fields.update(nodes.placement_fields(record))
    if "retain_forms" in record:
        if record["retain_forms"] is not True:
            raise ValueError("invalid audit selection")
        fields.add("retain_forms")
    length = len(record["steps"])
    if "resume_from" in record:
        fields.update(("resume_from", "resume_sha256", "reused_steps"))
        if (not isinstance(record["resume_from"], str) or not re.fullmatch(r"run_[0-9a-f]{32}", record["resume_from"])
                or record["resume_from"] == record.get("run_id")
                or not isinstance(record.get("resume_sha256"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", record["resume_sha256"])
                or type(record.get("reused_steps")) is not int or not 0 <= record["reused_steps"] <= length):
            raise ValueError("invalid resume provenance")
    if record.get("status") == "succeeded":
        if "file_sha256" in record:
            fields.add("file_sha256")
        if record.keys() != fields | {"result", "result_sha256"} or length != count:
            raise ValueError("incomplete or unexpected success record")
        if "resume_from" in record and not record["reused_steps"]:
            raise ValueError("missing reused steps")
        return count
    if "checkpoint_sha256" in record:
        fields.update(("checkpoint_sha256", "checkpoint_scope", "checkpoint_count"))
    if "interrupted_step" in record:
        fields.add("interrupted_step")
    if record.get("status") != "failed" or record.keys() != fields | {"error"}:
        raise ValueError("invalid run status or fields")
    error = record["error"]
    if (not isinstance(error, dict) or error.keys() not in ({"code", "message"}, {"code", "message", "reason"})
            or not isinstance(error["code"], str) or not isinstance(error["message"], str)):
        raise ValueError("invalid run error")
    if "reason" in error and (error["reason"] != "asset_not_found" or error["code"] != "environment_failed" or length):
        raise ValueError("invalid asset failure")
    code = error["code"]
    if "checkpoint_sha256" in record and code not in _CHECKPOINT_FAILURES:
        raise ValueError("this failure cannot supply a checkpoint")
    if code in ("invalid_plan", "environment_failed", "storage_quota_exceeded") and length == 0 and "compute_node" not in record:
        return 0
    if code == "compute_node_unavailable" and length < count:
        if length and ("checkpoint_sha256" not in record or "compute_node" not in record):
            raise ValueError("unverified steps before dispatch failure")
        return length
    if code in ("worker_interrupted", "checkpoint_failed", "resume_unavailable") and length <= count:
        if code == "worker_interrupted" and length and "checkpoint_sha256" not in record:
            raise ValueError("unverified interrupted steps")
        return length
    if code in ("cancelled", "cancellation_check_failed", "cancellation_cleanup_failed") and length < count:
        return length
    if code in ("step_failed", "step_timeout") and 0 < length <= count:
        return length - 1
    if code == "cleanup_failed" and length == count:
        return count
    raise ValueError("step count inconsistent with run failure")


def verify_record(record: dict, graph: dict, operators: _Operators) -> None:
    """Check consistency without replay. Digests do not authenticate execution.

    The caller verifies the plan, envelope digest and three storage identities.
    """
    completed = _completed_count(record, len(graph["nodes"]))
    historical = historical_bindings(graph, operators)
    legacy = (historical and not record.get("retain_forms") and
              (not completed or (isinstance(record["steps"][0], dict) and "port_sha256" not in record["steps"][0])))
    # A missing runtime only permits reading an existing record. It does not
    # relax the port digest requirements for records written after that change.
    graph, keys = _bindings(graph, operators, history=historical or bool(missing_runtimes(operators)))
    code = record.get("error", {}).get("code")
    dispatched = code == "compute_node_unavailable" and "compute_node" in record
    if dispatched and not legacy and "interrupted_step" not in record:
        raise ValueError("missing interrupted step after dispatch")
    if "interrupted_step" in record:
        if ((code != "worker_interrupted" and not dispatched) or completed >= len(keys)
                or record["interrupted_step"] != interrupted_step(graph["nodes"][completed])):
            raise ValueError("inconsistent interrupted step")
    if "reason" in record.get("error", {}) and not any(operators[key][0]["environment"] for key in keys):
        raise ValueError("no asset requirement in this run")
    if record.get("reused_steps", 0) > completed:
        raise ValueError("invalid reused step count")
    values = {}
    try:
        boundary = record.get("checkpoint_count", completed)
        if "checkpoint_sha256" in record:
            # A failed atomic replacement can leave a newer step in the log
            # than in the one verified checkpoint (docs/protocol/capsule-run.md).
            previous = record["error"]["code"] == "checkpoint_failed" and boundary == completed - 1
            if (type(boundary) is not int or boundary <= 0
                    or (boundary != completed and not previous)
                    or not isinstance(record["checkpoint_scope"], str)
                    or not re.fullmatch(r"[0-9a-f]{64}", record["checkpoint_scope"])
                    or record["checkpoint_sha256"] != checkpoint_digest(record)):
                raise ValueError("invalid checkpoint chain")
        auditing = record.get("retain_forms", False)
        published = record["status"] == "succeeded"
        needed = None if legacy or auditing else _needed(graph, boundary, operators)
        if needed is not None and boundary < completed:
            node = graph["nodes"][boundary]
            for port, kind in operators[keys[boundary]][0]["outputs"].items():
                ref = f"{node['id']}.{port}"
                if kind == "form":
                    needed.discard(ref)
                else:
                    needed.add(ref)
        if published:
            files = graph["outputs"] if legacy else _files(graph, operators)
            result = record["result"]
            if (not isinstance(result, dict) or result.keys() != files.keys()
                    or record["result_sha256"] != _digest(result)):
                raise ValueError("run result or digest mismatch")
            for name, ref in files.items():
                if ref in values and _encode(values[ref]) != _encode(result[name]):
                    raise ValueError("conflicting run result aliases")
                values[ref] = result[name]
        for index, step in enumerate(record["steps"]):
            node, key = graph["nodes"][index], keys[index]
            if index < completed:
                _check_step(step, node, key, operators[key][0]["outputs"], needed, legacy=legacy, final=values)
            elif step != _step(node, key):
                raise ValueError(f"inconsistent run step at index {index}")
        if published:
            if legacy and "file_sha256" in record:
                raise ValueError("unexpected digests on historical result")
            if not legacy and record.get("file_sha256") != _file_digests(result):
                raise ValueError("writer output file digest mismatch")
    except (TypeError, RecursionError) as exc:
        raise ValueError("invalid JSON in run record") from exc
