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

from .. import nodes
from ..assets import blob_store
from ..graphs.bindings import OperatorKey, _identity, normalize, validate_declaration


# SHA-256 of canonical metadata and exact UTF-8 source, respectively. Process
# isolation is not a sandbox: never run arbitrary code, even from a valid plan.
_APPROVED = {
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


def _encode(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False,
                      separators=(",", ":")).encode("utf-8")


def _digest(value) -> str:
    return hashlib.sha256(_encode(value)).hexdigest()


def has_approved_identity(key: OperatorKey) -> bool:
    """A reserved identity still requires the exact declaration and source in check_trusted."""
    return key in _APPROVED


def check_trusted(operators: _Operators) -> None:
    """Check the entire set before preparing any environment or running any source."""
    if not isinstance(operators, dict) or not operators:
        raise ValueError("expected frozen operators")
    for key, pair in operators.items():
        if not has_approved_identity(key) or type(pair) is not tuple or len(pair) != 2:
            raise ValueError(f"unapproved operator: {key!r}")
        metadata, source = pair
        validate_declaration(metadata)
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
    if sys.platform == "win32" and "python_runtime" in metadata:
        # CPython 3.10 on Windows needs the system directory to initialize.
        import os

        if not os.environ.get("SystemRoot"):
            raise ValueError("Windows system directory unavailable")
        env["SystemRoot"] = os.environ["SystemRoot"]
    return env


def _wheels(metadata: dict) -> dict[str, str]:
    return {item["mount"]: item["selector"]["sha256"] for item in metadata.get("assets", ())
            if item["mount"].endswith(".whl")}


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
if "python_version" in request:
    wanted = tuple(map(int, request["python_version"].split(".")))
    if sys.version_info[:len(wanted)] != wanted:
        sys.exit("Python runtime changed after preparation")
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
    if "python_runtime" not in metadata:
        return sys.executable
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
    if "python_runtime" in metadata:
        request["python_version"] = metadata["python_runtime"]["version"]
    command = [program, "-I", "-B", "-S", "-c", _WORKER]
    try:
        if node:
            command = nodes.srun_command([*command, node["name"], env["HOME"]], node["name"],
                                         partition=node.get("partition", "").removesuffix("*"), immediate=True)
            env = {**env, **nodes.scheduler_environment()}
        process = subprocess.run(
            command, env=env, cwd=directory, timeout=_TIMEOUT_SECONDS, capture_output=True,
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


def _bindings(graph: dict, operators: _Operators) -> tuple[dict, list[OperatorKey]]:
    check_trusted(operators)
    graph = normalize(graph, {key: pair[0] for key, pair in operators.items()})
    keys = [_identity(node["operator"]) for node in graph["nodes"]]
    if set(keys) != operators.keys():
        raise ValueError("unexpected operator in frozen plan")
    return graph, keys


def _step(node: dict, key: OperatorKey) -> dict:
    metadata_hash, source_hash = _APPROVED[key]
    return {"id": node["id"], "operator": node["operator"], "status": "failed",
            "metadata_sha256": metadata_hash, "source_sha256": source_hash}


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


def _complete(step: dict, outputs: dict, metadata: dict, values: dict) -> None:
    declared = metadata["outputs"]
    if not isinstance(outputs, dict) or outputs.keys() != declared.keys():
        raise ValueError("operator returned undeclared or missing outputs")
    for port, kind in declared.items():
        if kind == "text" and not isinstance(outputs[port], str):
            raise ValueError(f"expected text on output {port}")
        if kind == "form":
            _validate_form(outputs[port])
    step.update(status="succeeded", outputs=outputs, outputs_sha256=_digest(outputs))
    values.update({f"{step['id']}.{port}": value for port, value in outputs.items()})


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
            runtime_cache: Path | None = None) -> dict:
    """Execute an already verified plan. The caller owns admission and persistence."""
    steps = []
    placement = {}
    code = "invalid_plan"
    cache = error = None
    try:
        if not isinstance(operators, dict) or not isinstance(inputs, dict):
            raise ValueError("expected frozen operators and raw inputs")
        operators = operators.copy()
        graph, keys = _bindings(graph, operators)
        if inputs.keys() != graph["inputs"].keys() or not all(type(v) is str for v in inputs.values()):
            raise ValueError("raw inputs must match the declared text ports")
        values = {f"input.{key}": value for key, value in inputs.items()}

        code = "environment_failed"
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
            env = environments[key]
            wheels = _wheels(metadata)
            if wheels or "python_runtime" in metadata:
                from .wheels import validate_environment

                options = {}
                if "python_runtime" in metadata:
                    from .python_runtime import prepare

                    version, modules, missing = prepare(metadata, env, source, _TIMEOUT_SECONDS)
                    options.update(python_version=version, stdlib_names=modules, missing_stdlib=missing)
                validate_environment(Path(env["HOME"]), wheels, metadata["assets"], source, **options)
        run_step = _run
        if data is not None and len(reuse) < len(keys):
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
        for index, (node, key) in enumerate(zip(graph["nodes"], keys)):
            code = "cancellation_check_failed"
            if cancelled is not None and cancelled():
                error = {"code": "cancelled", "message": "Cancelled before next step"}
                break
            step = _step(node, key)
            connected = _connected(node["inputs"], values)
            if index < len(reuse):
                # The storage layer verified the prior run before admission.
                code = "resume_unavailable"
                _complete(step, reuse[index]["outputs"], operators[key][0], values)
                if _encode(step) != _encode(reuse[index]):
                    raise ValueError("Prior step does not match this computation")
                steps.append(step)
            else:
                code = "checkpoint_failed"
                if checkpoint is not None:
                    checkpoint(steps, running=True)
                code = "step_failed"
                steps.append(step)
                outputs = run_step(environments[key], operators[key], connected, node["params"])
                _complete(step, outputs, operators[key][0], values)
            code = "checkpoint_failed"
            if checkpoint is not None:
                checkpoint(steps, running=False)
        else:
            result = _connected(graph["outputs"], values)
            result_hash = _digest(result)
    except nodes.ComputeNodeError as exc:
        if code == "step_failed":
            # Dispatch did not produce an operator response. Keep only the verified prefix.
            steps.pop()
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
    if error is not None:
        return {"status": "failed", "steps": steps, "error": error, **placement}
    return {"status": "succeeded", "steps": steps, "result": result, "result_sha256": result_hash, **placement}


def checkpoint_digest(record: dict) -> str:
    """Recompute the chain head from the ordered outputs and their frozen identities."""
    head = _digest([record["capsule_id"], record["revision"], record["run_id"], record["checkpoint_scope"],
                    record.get("resume_from"), record.get("resume_sha256"), record.get("reused_steps", 0)])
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
        if record.keys() != fields | {"result", "result_sha256"} or length != count:
            raise ValueError("incomplete or unexpected success record")
        if "resume_from" in record and not record["reused_steps"]:
            raise ValueError("missing reused steps")
        return count
    if "checkpoint_sha256" in record:
        fields.update(("checkpoint_sha256", "checkpoint_scope", "checkpoint_count"))
    if record.get("status") != "failed" or record.keys() != fields | {"error"}:
        raise ValueError("invalid run status or fields")
    error = record["error"]
    if (not isinstance(error, dict) or error.keys() not in ({"code", "message"}, {"code", "message", "reason"})
            or not isinstance(error["message"], str)):
        raise ValueError("invalid run error")
    if "reason" in error and (error["reason"] != "asset_not_found" or error["code"] != "environment_failed" or length):
        raise ValueError("invalid asset failure")
    code = error["code"]
    if "checkpoint_sha256" in record and code not in (
            "step_failed", "step_timeout", "worker_interrupted", "cancelled", "compute_node_unavailable"):
        raise ValueError("this failure cannot supply a checkpoint")
    if code in ("invalid_plan", "environment_failed") and length == 0 and "compute_node" not in record:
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
    graph, keys = _bindings(graph, operators)
    completed = _completed_count(record, len(keys))
    if "reason" in record.get("error", {}) and not any(operators[key][0]["environment"] for key in keys):
        raise ValueError("no asset requirement in this run")
    if record.get("reused_steps", 0) > completed:
        raise ValueError("invalid reused step count")
    values = {}
    try:
        if "checkpoint_sha256" in record:
            if (type(record["checkpoint_count"]) is not int or not completed
                    or record["checkpoint_count"] != completed
                    or not isinstance(record["checkpoint_scope"], str)
                    or not re.fullmatch(r"[0-9a-f]{64}", record["checkpoint_scope"])
                    or record["checkpoint_sha256"] != checkpoint_digest(record)):
                raise ValueError("invalid checkpoint chain")
        for index, step in enumerate(record["steps"]):
            if not isinstance(step, dict):
                raise ValueError("invalid run step")
            key = keys[index]
            expected = _step(graph["nodes"][index], key)
            if index < completed:
                _complete(expected, step.get("outputs"), operators[key][0], values)
            if _encode(step) != _encode(expected):
                raise ValueError(f"inconsistent run step at index {index}")
        if record["status"] == "succeeded":
            # Canonical bytes distinguish JSON values such as true, 1 and 1.0.
            result = _encode(_connected(graph["outputs"], values))
            if (_encode(record["result"]) != result
                    or record["result_sha256"] != hashlib.sha256(result).hexdigest()):
                raise ValueError("run result or digest mismatch")
    except (TypeError, RecursionError) as exc:
        raise ValueError("invalid JSON in run record") from exc
