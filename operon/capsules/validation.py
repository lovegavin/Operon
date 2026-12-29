"""Scientific evidence carried by each operator under docs/protocol/operator.md."""

from __future__ import annotations

from fractions import Fraction
from hashlib import sha256
import json
import math

from ..graphs.bindings import _check_params, _identity, operator_ref, validate_declaration
from ..libraries.manifest import _unique_fields
from . import documentation
from .sources import SourceTree


# Bind the reviewed evidence as well as the implementation. A recalculated
# manifest alone cannot distinguish a rewritten comparison from an original.
_REVIEWED = {
    ("operon-association", "1.0.1", "association.cramer_v"):
        "58eecf5689bd642379444e7ae7124785bcfc65aee883c7d7f575fc0617e7e3d2",
    ("operon-association", "1.0.1", "association.kendall_tau_b"):
        "f52a966b5dd67d45d0a66395fa4147eda23a1da2da8f1c6ae7d1d3bfe7338d5d",
    ("operon-association", "1.0.1", "association.pearson_contingency"):
        "5865ec48a1f1b5b0731be8f03076dca02d0239ae556cc7446b70a5b920431795",
    ("operon-association", "1.0.1", "association.somers_d"):
        "448cbcf38a43d3f8cc269ce8a4b32ef74da838753a076ab7e6afad1fd6719738",
    ("operon-association", "1.0.1", "association.tschuprow_t"):
        "d8bfd4d69225d3b8a38ba8fee55f4050fdbb7b32f6ab3058d53980efee2a9756",
    ("operon-classification", "1.0.2", "classification.classification_metrics"):
        "b3f15e2dc53d87a48d25054cd5baf51424ba97cd68fdccaaa49ed6b0ac943144",
    ("operon-classification", "1.0.2", "classification.decision_curve"):
        "a5e1ea48f6c9cb6ceccab78ff69347b2ad49e51809bb66b52e806239ddab6faf",
    ("operon-classification", "1.0.2", "classification.delong_auc"):
        "0e3ade3d429cd9cec7355007df9f95ead115e903ab3bc84360449c1494f11710",
    ("operon-classification", "1.0.2", "classification.precision_recall_curve"):
        "7f88380c4eb39f7448a6af3f1eaf999b54b456a4226a3ec02fd40dffd373fce8",
    ("operon-classification", "1.0.2", "classification.roc_comparison"):
        "0282b54187a023fa5ed72441af4cf7f3551ce8f13f19fce631bbcf3a207a4a6f",
    ("operon-classification", "1.0.2", "classification.roc_curve"):
        "2fa0c45dc7255878c0e4be1e4eb361098f6375552c660d199d82de8fc849ad98",
    ("operon-classification", "1.0.2", "classification.youden_index"):
        "193533ddd4d49759ab085c223d0e93f10c0e39a199715f257bb76a51c20bf4d7",
    ("operon-influence", "1.0.1", "influence.cooks_distance"):
        "b7c93b6d15a308ac14856671c5e0f9811ac4c116c0c1c17858c0009f191a2903",
    ("operon-influence", "1.0.1", "influence.covratio"):
        "9925672194ba29c7bdb8db9da432319addd7e8d7404e9f6b77fc2f2141c2aa98",
    ("operon-influence", "1.0.1", "influence.dfbetas"):
        "c475fecbd586538f53f54a28538470b2ef880fc7c89d9f1c871ea0f5bcb3bad2",
    ("operon-influence", "1.0.1", "influence.dffits"):
        "b3ac932f8bacb1188f425472804bb266276ed4c3847fa535d97c4f60ee4cfbba",
    ("operon-influence", "1.0.1", "influence.leverage"):
        "d57d4fe6fb15b565cfcedff626c0da20b932837c1fc42c780dcad8fe563401b4",
    ("operon-influence", "1.0.1", "influence.press"):
        "e2504b7198af20c27488edd57f354d260355554de466b39d53c25bac41cd3583",
    ("operon-influence", "1.0.1", "influence.standardized_residuals"):
        "b05729d7a049bb4d200e9833282220c6bc1bd455395715b457e3610ea641400a",
    ("operon-influence", "1.0.1", "influence.studentized_residuals"):
        "56d9a42a0860c01b1538cea146270a822ee0005a885102b355693d340ee4fa49",
    ("operon-matrix", "1.3.1", "matrix.cpm"):
        "8e5d8d5f65822f2ac76323e4f9cf061b95cd889699a92155b632fc4ffe4f0730",
    ("operon-matrix", "1.3.1", "matrix.read_mtx"):
        "2ea9163c947d81c16530ee76394ce6df2b2dae915ffaaf32ca91597fb3f4e86f",
    ("operon-matrix", "1.3.1", "matrix.score_difference"):
        "5a6ae08faa31702fa1a05c3c01089eca13803d20ab9c3ebce9c271efcc8db0ee",
    ("operon-matrix", "1.3.1", "matrix.select"):
        "4125796a1063af3960ff1c4ee36ec97b18f9bae8db3f2b8ca1a11eee8024031e",
    ("operon-matrix", "1.3.1", "matrix.to_mtx"):
        "15dc2c19a3805831b7639b2e4092f1ac6c4820c1991f1bfed2c952c31bba437c",
    ("operon-partition", "1.1.1", "partition.adjusted_rand_index"):
        "c85a65fd6d451f41ad90ed881335a7cfe8616b6c0f657d37200dd6a4dbae0bc0",
    ("operon-partition", "1.1.1", "partition.fowlkes_mallows"):
        "389cc43b21fa3050d32bf1e3102f00a1201c16c5f42c316b89cddb93b373c381",
    ("operon-partition", "1.1.1", "partition.homogeneity_completeness_v_measure"):
        "c79606dac7a28fcd1cfe8fedc404efe19b4df0971a84863658e4da147d46dfa5",
    ("operon-partition", "1.1.1", "partition.mutual_info_score"):
        "4e80daadfd0c6ebf7885c8936224089e0fe8289b8725a98c72ce6bd9aaab4fe5",
    ("operon-partition", "1.1.1", "partition.normalized_mutual_info"):
        "c6fefdbbea086511026e4b45b8e9abb17cd681b1b18e1ec59db816320fea6dcf",
    ("operon-partition", "1.1.1", "partition.pair_confusion_matrix"):
        "8beebf35cf36ce9a18f390cb6254b23b290512794063caa807583b6b31261821",
    ("operon-partition", "1.1.1", "partition.rand_index"):
        "a5fba18cf9b0d1a03ef5086b228217889ebdf37dd869ba87b28a17c3cdbc3c88",
    ("operon-partition", "1.1.1", "partition.variation_of_information"):
        "e16f61bf93eb88383931f7563a9036e37f498e4a373cf38159516c3da5902959",
    ("operon-seed", "2.7.1", "operon-seed.describe"):
        "f13744a4f267184eb16a4e2376f4c4f9474af5b59a2e9546928ada82e8a23c08",
    ("operon-seed", "2.7.1", "operon-seed.impute"):
        "5c5a0d1284d5cbc0606b296c9ff8ba3c12a3b70f4f2169c5adc234573c93aadd",
    ("operon-seed", "2.7.1", "operon-seed.log_transform"):
        "0468980f6791a819798a1089b7a513b17465f21f229f80f953bcd1603fd64907",
    ("operon-seed", "2.7.1", "operon-seed.min_max_scale"):
        "1b974df95c80f5b7d06cdd8c609a1bc770711132e1ebbe28179f1fef68e7c6a0",
    ("operon-seed", "2.7.1", "operon-seed.missing"):
        "50497cd7a78c5b588f11618ffc0343c57222722ec8605a8e5b848d832a4554c3",
    ("operon-seed", "2.7.1", "operon-seed.rank_transform"):
        "8740c34a4900838910102596ebc9f1ce1b602702ab834fff95852126cb925ecd",
    ("operon-seed", "2.7.1", "operon-seed.read_table"):
        "411e25f07fd268d3db7aafd695570230d78eabfd2b3da05972b4cb56ba1d1e20",
    ("operon-seed", "2.7.1", "operon-seed.robust_scale"):
        "0e9dbb5a3c6f4a1879748f86a41d146ee2d9301d023c7724d05052e25da44b01",
    ("operon-seed", "2.7.1", "operon-seed.scale_features"):
        "915cc06ab5a6bef65ce394c8bdd1ba1bc4ee257d77a26675598b0f9540b5fde0",
    ("operon-seed", "2.7.1", "operon-seed.softmax"):
        "50ea8e69bf1b1e59aa93ba832667f38225e5f898a4f40fdc574c486ef78c13ac",
    ("operon-seed", "2.7.1", "operon-seed.to_csv"):
        "c847e59424399ecf8e9f927ee3f5dbb80bf1a627ab336c32635bab9cac4a9f3c",
    ("operon-seed", "2.7.1", "operon-seed.transpose"):
        "200eb9aeaab545c5a0e70f8d764b90b6da5aa8fc3f125af519aa2f820d91734b",
    ("operon-seed", "2.7.1", "operon-seed.winsorize"):
        "8f80f6b354333a3ab4f4b1179552e3c7e2bc07314d5017ecc91db4a96e70e9fa",
    ("operon-seed", "2.7.1", "operon-seed.zscore"):
        "9deaa5fe4142a2d78a15b8f36613da76a419f5906cb1a73476fa31fa32dfe35e",
    ("operon-spatial", "1.4.1", "spatial.agreement"):
        "d06003d008b0be35524028ea3779668b7ac16e6f712c236193dcb5ac859b9274",
    ("operon-spatial", "1.4.1", "spatial.neighbors"):
        "48e6206e3a06670a54296cc8de38aaa8080a2a536096c3bacf0cda3935a642f0",
    ("operon-spatial", "1.4.1", "spatial.normalize"):
        "ea4339129f57a6e3d12ce99edd770dba4350618f7bf15cb9d769c0aeecf19ab1",
    ("operon-spatial", "1.4.1", "spatial.partition"):
        "29f5bb2c1e0e0777604f958c27e53a1f89c74b6a2d510021132d90c90b901719",
    ("operon-spatial", "1.4.1", "spatial.read_reference"):
        "eed6e55a3bfcfbe70723d7b06328de1d17ac4185c008c6476845ed4fbc1876db",
    ("operon-spatial", "1.4.1", "spatial.smooth"):
        "ccd0f1a1e5212317aa5354c08c5d55b2c51f8fd73581b9ee91cacdc7bca8fccd",
    ("operon-statistics", "1.5.1", "statistics.agostino_test"):
        "12b9e5dd0864bc7f01c82b9ad675dbbd99e4197cac2514f113c84c3b751b4495",
    ("operon-statistics", "1.5.1", "statistics.anova"):
        "047f6ccff2f9029c927cb1e7ae524b5802e49bb6643aed3d59fc985f3461bbb3",
    ("operon-statistics", "1.5.1", "statistics.anscombe_test"):
        "cc19e7b5b06df2d64b5b778b0478b6712ca95b9ffdd1e1a9913739e9c9acc2af",
    ("operon-statistics", "1.5.1", "statistics.bartlett"):
        "d388c690da8a456766e38966d3f0d26e0dc10f3ee2c9072fd1ab665ed2095de2",
    ("operon-statistics", "1.5.1", "statistics.bh_adjust"):
        "19e09726e54f2387ddc4f85152440f8a278daa5c9649c2c27877eeecfe0a32ec",
    ("operon-statistics", "1.5.1", "statistics.bonferroni"):
        "6247b3e662f6569b99af16d6188185f7ba804556d83e8c4b0dc8dec81fb9e702",
    ("operon-statistics", "1.5.1", "statistics.by_adjust"):
        "d283eee84975c0700eee5ffd6dad2fb3c4c551fca828fae98b68bf95e0ae0933",
    ("operon-statistics", "1.5.1", "statistics.chi_square"):
        "80874623baeb1c23d25fb375601bf7917b78cc88c3d2aff4e691bb7b06aa09b8",
    ("operon-statistics", "1.5.1", "statistics.fisher_exact"):
        "f400266809d4cf60d3905c3f3c8d62e6cd386eeac524a634ddd55efd1cac5554",
    ("operon-statistics", "1.5.1", "statistics.friedman"):
        "2a68b520faf45925f08d010626fdb815e4358e0f47c10e215a69cd9cadcb6bc0",
    ("operon-statistics", "1.5.1", "statistics.g_test"):
        "fb3f37c9c3240da63904f9afbcb9735295e6599ec1297d69a1fcf1b140e3de9b",
    ("operon-statistics", "1.5.1", "statistics.holm_adjust"):
        "048f9596cf68189b65d0cdbabb4780cdf0d5a1422d009d5904fb8f1f9207e0a0",
    ("operon-statistics", "1.5.1", "statistics.jarque_bera"):
        "edd3b1442e5d4bccea3ebd25f6e2ef55d2a306c261cce736984333fccc445f0d",
    ("operon-statistics", "1.5.1", "statistics.kruskal"):
        "6f509f8ab35e54feccb53accb93f662becc96eab9132d0cfb3b51fdc03c5e644",
    ("operon-statistics", "1.5.1", "statistics.levene"):
        "df5a105b72a1d6263b3a9c62aeecdc78e4cac008a65a22f6c15846ccc161ede1",
    ("operon-statistics", "1.5.1", "statistics.mann_whitney"):
        "1820a6c31edb448caf8963b7bf120789b5340bc4dcfe0e70ba158cfce4959b38",
    ("operon-statistics", "1.5.1", "statistics.mcnemar"):
        "66687d12f1f473d8ff8bea6e08eddccc1ebbaba2d298c612045545d836017e68",
    ("operon-statistics", "1.5.1", "statistics.normaltest"):
        "3a1047308c06f1edab93098dd7159b6747e32d8d6c7af8f97d8757e8394a3e5d",
    ("operon-statistics", "1.5.1", "statistics.sign_test"):
        "9b5e20979301e4d884cff3ba887d0d63006b6beee85459f2ab5ded4c1814a4a8",
    ("operon-statistics", "1.5.1", "statistics.ttest_independent"):
        "49ea6eb244ef9e4fd43e73f9b15b3ed3774f4356d448823b37039731b08e706a",
    ("operon-statistics", "1.5.1", "statistics.ttest_one_sample"):
        "aa429a514df0739d1f9ea260ebb0cedfc399428facce68745274e98cacb2bd12",
    ("operon-statistics", "1.5.1", "statistics.ttest_paired"):
        "2a5b1585157f8753be2af1831dc867994374b3afa81f7d97c53a81b11763691a",
    ("operon-statistics", "1.5.1", "statistics.var_test"):
        "9f4fc22b5f6e3ae4845be4d455aa459f6d41333e538428cdd228085eef5356f9",
    ("operon-statistics", "1.5.1", "statistics.welch_anova"):
        "5dc4bdbdeb855f761cf996e6f6dc1bb58e001282b03da51d98114a0b8616ecdd",
    ("operon-twosample", "1.0.1", "twosample.ansari_bradley"):
        "444af3f47db05caccc8f6b1cea99cf86028d673d76cb71ae6bf50e3f2b58457f",
    ("operon-twosample", "1.0.1", "twosample.mood_median_test"):
        "7d402b0ff0770dcc5c1a96492dc10998198b52191121af1c9a1a1d9a2c6a39fd",
    ("operon-twosample", "1.0.1", "twosample.mood_scale"):
        "fff62c815e4e971abb027651b145bd5cd094da7c258661e3455ffaa8f9c250c2",
    ("operon-twosample", "1.0.1", "twosample.yuen_test"):
        "2964e60691cf76b2e1c4992e04d329bda8fe5de3a3a69c168b61c7aec4fb577d",
    ("tables", "1.4.1", "chart.bar"):
        "7f7a663fb91435bd2b1a8250d728d2a9ca64daa8ae3cbecd1bc2ec9c260dfce1",
    ("tables", "1.4.1", "report.summary"):
        "e40e16b42858c54f80d77d4bcc47ece2e73ee4c4dc21ae52142c108b491fdf36",
    ("tables", "1.4.1", "table.group"):
        "99b0c30032ac7176b06605b9d3e2c02198494c08c1eeeb7b474e53dcbcf71449",
    ("tables", "1.4.1", "table.m49_region"):
        "e4f6fcfd18f9d2a021efc730883d8987c480e733772d20f24b8c3157991dd0ec",
    ("operon-forecast", "1.0.0", "forecast.binary_set"):
        "c005de9c267aa0730b3be3f49bfae654a28ee3f1c0bcc01299cb1e974f430f49",
    ("operon-forecast", "1.0.0", "forecast.changepoints"):
        "a88e84931bf2901f2e55e893cda177cbd1952fc9e8bf0fff8f49b9ad3e70b882",
    ("operon-forecast", "1.0.0", "forecast.interval"):
        "a299e3807d94a7227d5c72dd4bdcdbdd0717c7fe7a07e6f2f60b47bb57bf00b2",
    ("operon-forecast", "1.0.0", "forecast.local_level"):
        "2faa103c9d5de1285d0940e44c30970491efdea8c862228a04851ee52cef885a",
    ("operon-forecast", "1.0.0", "forecast.viterbi"):
        "aa8bc208c2cb84ff23dd13a0ac947900e1ef9beb7d1430a6e1abc2d354b7e899",
    ("operon-glm", "1.0.0", "glm.gamma"):
        "d17a445a46791980ee7b74e7bf850c32adbe4c7d1748c3c5e7538518cbe6f23d",
    ("operon-glm", "1.0.0", "glm.inverse_gaussian"):
        "aa34c1f3a47c5aa98643546aedce91a2ae4a351761078145c31ba53b4aff4b54",
    ("operon-glm", "1.0.0", "glm.negative_binomial"):
        "f9a8f769e244a2a9159ee636483a1609756e463afdf1c468c07a68af2a73ee47",
    ("operon-glm", "1.0.0", "glm.poisson"):
        "6d23c567230c01b1b4ee757f8493c2d6337f8f3ef838c6f37895d72bfc6df3d6",
    ("operon-annotation", "1.0.0", "annotation.expand"):
        "423b0c1229a82d90ea6742be16a0462d256c655832b6880cca656d49e8c6d3b6",
    ("operon-alignment", "1.0.0", "alignment.join"):
        "0ed66c99a22cf9c3fc3f4984a74f6ecf6c005137d9484ad5dbe47cca474ab818",
    ("operon-binomial", "1.0.0", "binomial.interval"):
        "35a9ac20550908431d1e65c1e5f22dbb323eee5eab487fbbcbeda8358a9088a9",
    ("operon-posthoc", "1.0.0", "posthoc.conover"):
        "17974a054d6522da84ce722328db0f043dda9fb59f0954d280291ad050c48830",
    ("operon-posthoc", "1.0.0", "posthoc.dunn"):
        "815bf99bc5c479e5e3156cf2d90bacc333bf8deb984e59293270639d779dedb2",
    ("operon-probability", "1.0.0", "probability.correction"):
        "f279be668ebc1fabf3968b94058d94a7e4a2ec5c05177aae3c2ab3ee2cfcf0df",
    ("operon-probability", "1.0.0", "probability.fisher_combined"):
        "a5ee423a5286870a34dedb0d08e62499359993839c2b96c9b2ab2af31541e291",
    ("operon-probability", "1.0.0", "probability.storey_qvalue"):
        "50a01ad9a9b78807b10db1dc2268fad349ddf51e8ee9f613412060e17dc46530",
    ("operon-partial", "1.0.0", "partial.pearson"):
        "a1c8579c64ef480a717e7a33d23f0e9ef8eb72cf17ef2c3de28c8029ee964065",
    ("operon-similarity", "1.0.0", "similarity.sample_matrix"):
        "3207c7297c69de646289af4eb910b4b15b0dadac751d9e1fda74d4ffc8604ac3",
    ("operon-grayscale", "1.0.0", "grayscale.otsu_mask"):
        "1f17334e0ece2ca530739fd39fd81b2167ddefd004f21a791cf61a478ce85cb4",
    ("operon-calibration", "1.0.0", "calibration.calibration_curve"):
        "4db456923c1d48fe6e8fb0f1bdddb2caff0fb6a9930012a264db448ce3ac3c51",
    ("operon-calibration", "1.0.0", "calibration.calibration_slope"):
        "bb3436938ad12eadefd7b9aab0a04665e1c245b95eee8dfb68f003a297e5c394",
    ("operon-calibration", "1.0.0", "calibration.hosmer_lemeshow"):
        "e1ebe92d0a37546f2127543261647e116f27fd6d1a16c1300f15f98d85664bec",
    ("operon-agreement", "1.0.0", "agreement.bhapkar_test"):
        "c36ddb0289ac49ba51637c48783c78c06a7be834043d41d2448c36739b6293a3",
    ("operon-agreement", "1.0.0", "agreement.cochran_q"):
        "a63edf5282624f063a0c21276f3e0d6b6c3a91d0d09c402009b95623b5d2c442",
    ("operon-agreement", "1.0.0", "agreement.cohens_kappa"):
        "61a8be85e01c5403547cc3612451baff7b060fb0e485a9fe6a1e5c603eadb177",
    ("operon-agreement", "1.0.0", "agreement.fleiss_kappa"):
        "bf5bb9d0ee8fdda0c9af3d36a5503047ed98a892229a566362271046784a58f2",
    ("operon-agreement", "1.0.0", "agreement.stuart_maxwell_test"):
        "611a962edd633bc1e69b5e609b5b1eecc6bd6cd1885d952d2f35b642cdb60542",
    ("operon-diagnostics", "1.0.0", "diagnostics.breusch_godfrey"):
        "702dc3a601af3df41b11e6dd37c03e5440fd8da19296adab6d59c45da2175e6a",
    ("operon-diagnostics", "1.0.0", "diagnostics.breusch_pagan"):
        "2989308abee57fbb6e6103708a347d2a4f836cf86b2c5d8508d5bd4bc6b4a463",
    ("operon-diagnostics", "1.0.0", "diagnostics.reset_test"):
        "e87117f56c907cc513bb60a2ad89050279f6d03634bae0bebf284b1edc5b1056",
    ("operon-diagnostics", "1.0.0", "diagnostics.white_test"):
        "131c195edf7eaecf2d765f7ed5f34a1181d726f5fb3ccb089b62e7f7badccb26",
    ("operon-association", "1.0.0", "association.cramer_v"):
        "e4b2322c74d5d8b4483ad0a8059a4d2dc77a20d199de07e1c3631bdc58e3168c",
    ("operon-association", "1.0.0", "association.kendall_tau_b"):
        "d88a5aa323892688bcf9e9953e1399bc7b654198237bd557fc53ffbc73ce6c29",
    ("operon-association", "1.0.0", "association.pearson_contingency"):
        "8691e87590a70352360365c024684733eeae7901cd64aceaca9cc7a8346c47b4",
    ("operon-association", "1.0.0", "association.somers_d"):
        "8003984e8fbe52b626d45f37085919381e8fb9fa0377aa62cd912a67dc695d49",
    ("operon-association", "1.0.0", "association.tschuprow_t"):
        "a4f75a105304b5c0ee203231710068abe3217f693dd98505b301afde57c6160b",
    ("operon-twosample", "1.0.0", "twosample.ansari_bradley"):
        "e6caa2c4a71d8740bf267964e0b46fb03e736b2ef87bcfc188581e5f280847e1",
    ("operon-twosample", "1.0.0", "twosample.mood_median_test"):
        "cbfa6d5aed97a0d12d39f01e8b78315742c948cbfb485fd4be85388c599a736a",
    ("operon-twosample", "1.0.0", "twosample.mood_scale"):
        "b1f6fc9bdc3bfe0ca41c2a8375321e3a466a2df7f7cec0c28d244724ac3843c0",
    ("operon-twosample", "1.0.0", "twosample.yuen_test"):
        "a681c61fb943d96e6c0e41787cc49e33cedc06cebe610d599b5827deb135e160",
    ("operon-influence", "1.0.0", "influence.cooks_distance"):
        "c2b98c1285114384eec7d353f29af84386efad9b54ae0921c9c84ea33e001663",
    ("operon-influence", "1.0.0", "influence.covratio"):
        "6830902d07639eeb7b94520daf2285a85bf5a2389c9e3c96b119a73b61d60647",
    ("operon-influence", "1.0.0", "influence.dfbetas"):
        "7845a93ea7b12341daa32b97c8455a98acb0d74ad3c1f3765dae77c021cbf268",
    ("operon-influence", "1.0.0", "influence.dffits"):
        "da1b902f536d3590e33496f898e4d84273ec13d3be5ce830850b877939dd35a9",
    ("operon-influence", "1.0.0", "influence.leverage"):
        "549d5adc1570576d87ee1c9b5c9d5c4d63aa4a02a2d45f41829ff02a99067ba6",
    ("operon-influence", "1.0.0", "influence.press"):
        "334ebfd3e8b7a355b2f9b0934975b612604b3230dfe5f3740cc56cf62ea873ec",
    ("operon-influence", "1.0.0", "influence.standardized_residuals"):
        "e961c3c37f14f205caaf2893a30ed4b3b34e524c2379911d8509c49a46119478",
    ("operon-influence", "1.0.0", "influence.studentized_residuals"):
        "795c1304bb998203427990fd5a26994ead04456f9204740852096cbc169ce7f8",
    ("operon-classification", "1.0.1", "classification.classification_metrics"):
        "9b733f1c2b88ebcaa27717509f94e98370f6c987c719fc4cdae64227d6061335",
    ("operon-classification", "1.0.1", "classification.decision_curve"):
        "80d58319b4d02f95d317f574f3dea2dcd8d2e054ac246ccb922cbfbf7d45c70d",
    ("operon-classification", "1.0.1", "classification.delong_auc"):
        "6f3b2a8b17c1745b580a6d023d77cdb12c11b9d86016c37ae2dfde90a338bf76",
    ("operon-classification", "1.0.1", "classification.precision_recall_curve"):
        "ce8588579e18bafd5cb779e3504c829ab5d84115b3a00880e928d393a0ea8c35",
    ("operon-classification", "1.0.1", "classification.roc_comparison"):
        "c6c3c248ccd9fdcb7f53557f85a5e72bcbff5d9e3f8d6f47bf1fc0a78a12f138",
    ("operon-classification", "1.0.1", "classification.roc_curve"):
        "0bd910fa1881d144d6b0496a6d087ff0e73260bceba8da2786e53a591a3be14e",
    ("operon-classification", "1.0.1", "classification.youden_index"):
        "4e7a992b05592f2a4821836c81e30f8716664dd82427741ecf40d2b8ab989f2d",
    ("operon-matrix", "1.3.0", "matrix.cpm"):
        "882aa03174d50761b6df4db3e261e1681adfb82e11dac75e3f24aaba4b449809",
    ("operon-matrix", "1.3.0", "matrix.read_mtx"):
        "802edee48a7ef3be1b4101eccdc57380c776a714cebd41608ca6defe936d7056",
    ("operon-matrix", "1.3.0", "matrix.score_difference"):
        "d0568f0d8cff496bae3a8ccf44c739ba10eaaebad9bfe7df14dab156ad884863",
    ("operon-matrix", "1.3.0", "matrix.select"):
        "0ee0988e827cb9bce70c2f15fb3e2cca576f51d1ff714e5fdb0ebc73277d18be",
    ("operon-matrix", "1.3.0", "matrix.to_mtx"):
        "3478f069987f67c5f04c7655c7837cd883527ae1d8f18015e02aa1a53b95aa91",
    ("operon-partition", "1.1.0", "partition.adjusted_rand_index"):
        "1ba899b30e526f002ee33300a6b97554b446b5abf8b91f43a4fda2ff0b881bb0",
    ("operon-partition", "1.1.0", "partition.fowlkes_mallows"):
        "7c8312ea84dcb7d6ab13dae2627b1a78e3979bd2cdfcb1dede3497dbadbd7ba7",
    ("operon-partition", "1.1.0", "partition.homogeneity_completeness_v_measure"):
        "3484bd57e45fc8de777787937442c7300e4635e69a1e59ce757cad6cf40b11c6",
    ("operon-partition", "1.1.0", "partition.mutual_info_score"):
        "c1613546d13426c5452e5df90a058e620587cb7c2047786320f9798d1dc51ac5",
    ("operon-partition", "1.1.0", "partition.normalized_mutual_info"):
        "ce8d8f6696f4df7cca354421cd7ebf4d9727aba11f29b7b08847ae03eea70074",
    ("operon-partition", "1.1.0", "partition.pair_confusion_matrix"):
        "498c8cafeb24e347942a9fc7714dabedc922ff384d99f48d435b5461d4cfe163",
    ("operon-partition", "1.1.0", "partition.rand_index"):
        "ec7cba7c838db592c042856f142cb33e07cade51b483402f4449152a9dc9bd21",
    ("operon-partition", "1.1.0", "partition.variation_of_information"):
        "4a376a1ba2ad31fd5a1ac84d517da7d13c726d4402896111c112fa4e13607e20",
    ("operon-seed", "2.7.0", "operon-seed.describe"):
        "7096b5d50afe2be17b04c4bcaea4b2001df1ad9d9584d0e2f724b0f497cb42a1",
    ("operon-seed", "2.7.0", "operon-seed.impute"):
        "2656e23cfc64443fcb5ca9f4141072683350c7cf707f58a211edc53ab627ff00",
    ("operon-seed", "2.7.0", "operon-seed.log_transform"):
        "929366c4af96e8b8740c0c6be15375767399942414c6a10c28cac523dc4c6759",
    ("operon-seed", "2.7.0", "operon-seed.min_max_scale"):
        "b726769f385070f21987e7a0f1baf27f5eb7d60dd96b277621ce842971d626e7",
    ("operon-seed", "2.7.0", "operon-seed.missing"):
        "8cf686d43efcee66b3ae9498fa1ecf65fe77c584ca5b018c81ea321cac4c245d",
    ("operon-seed", "2.7.0", "operon-seed.rank_transform"):
        "bed008e1e785c7b71687647e7887f0f7db500ceb39e5b4a00aec406621207d8a",
    ("operon-seed", "2.7.0", "operon-seed.read_table"):
        "bb9369a0d96069266e6cbba9e50ff4dda71bab7ea660aaa57a54c290ec46ec57",
    ("operon-seed", "2.7.0", "operon-seed.robust_scale"):
        "a30ebbb798d3dab4ca885a73d607240edd99efcc8ed3bd55aea562aa52493679",
    ("operon-seed", "2.7.0", "operon-seed.scale_features"):
        "09bae1e20c9c3dd044ca6f74434873aa3f323653b4f5a3a66bad86eddc8aaa61",
    ("operon-seed", "2.7.0", "operon-seed.softmax"):
        "7b6183a2dd1a9b4429e4fe6014a81858acf8b582f1df985fc9ea800d19855579",
    ("operon-seed", "2.7.0", "operon-seed.to_csv"):
        "60c22906217e1f9ce00390a0120a8f7b038e4972ebce201e8d87d07f6bbc2354",
    ("operon-seed", "2.7.0", "operon-seed.transpose"):
        "ebabc698f7c4c3ff548ffe4c5234ede4acab0325d737a17ff6a88cbf9bd97e90",
    ("operon-seed", "2.7.0", "operon-seed.winsorize"):
        "5c1dffc91773cfe7a657075838883e7ea5da60dc1435775909a509cca6c85df8",
    ("operon-seed", "2.7.0", "operon-seed.zscore"):
        "b702d463176c3b362d7886e7f4dd233fc0e44c87784abaea2f1762128d83b858",
    ("operon-spatial", "1.4.0", "spatial.agreement"):
        "a3698761823a238dee79cbfecc9ff48dd4378532c842903d4a60693de160604c",
    ("operon-spatial", "1.4.0", "spatial.neighbors"):
        "0bd8efd03f70160e48572d1400fca5715608e446e4af8c9fefbfbe90c8e32384",
    ("operon-spatial", "1.4.0", "spatial.normalize"):
        "87836d3b5b761f4c4de2b530212bc5f66c57a93db7bd9323daa6ed7b4a8291e6",
    ("operon-spatial", "1.4.0", "spatial.partition"):
        "8b9af8649710cfdc6ffd8e8c39280a3916619cc4ce2f3bca32f670e882849ad4",
    ("operon-spatial", "1.4.0", "spatial.read_reference"):
        "b2123120043436d6e60308be0f8019df6d54bada057887af22ee872ffd558522",
    ("operon-spatial", "1.4.0", "spatial.smooth"):
        "03c225070bc956a6a4e6eb18a57553d2f52069f327d67a6e6291b19d35ca02ed",
    ("operon-statistics", "1.5.0", "statistics.agostino_test"):
        "f337eeb83f64d467e95f91dc09773dd34d17fc82c419dbd5cbf86e1e9c074645",
    ("operon-statistics", "1.5.0", "statistics.anova"):
        "d240f7c21137965d81db20182a606d2077764e4e17bc08cf8050f44715eda082",
    ("operon-statistics", "1.5.0", "statistics.anscombe_test"):
        "647f6614b26f487ed34ce9348ed8ebe4bcea3dbbf6bbf03a40f00f9d1d54e9f7",
    ("operon-statistics", "1.5.0", "statistics.bartlett"):
        "3a19b8aa66e3cdfb095a9bc20d625a83d2380dae282b8378bf93e81260191323",
    ("operon-statistics", "1.5.0", "statistics.bh_adjust"):
        "36735eb887482680f31175199bcdcad8de6773b4b708b6276223979fba7d5a35",
    ("operon-statistics", "1.5.0", "statistics.bonferroni"):
        "3aa5b8e7d24574cdaffe1259f12cbfe65534b5b6b342575de01f35e77c80153d",
    ("operon-statistics", "1.5.0", "statistics.by_adjust"):
        "02056c26ccd510ff673a3e4905b5de83bfa9c8246f91f0357c3c6d9e184d0ad7",
    ("operon-statistics", "1.5.0", "statistics.chi_square"):
        "d4110685ee85bca67fe1ce5a0f4d6659f8e0a59b4a503268b0e054aa383330de",
    ("operon-statistics", "1.5.0", "statistics.fisher_exact"):
        "5ffdd161edbb18b5575a2cb7cef00edab8e7ef726d53f9bfc70a74fbdda73c40",
    ("operon-statistics", "1.5.0", "statistics.friedman"):
        "2240e7832901fb4e37725d1d603f1eb54c238fe0d83ef5df579188e1675d3036",
    ("operon-statistics", "1.5.0", "statistics.g_test"):
        "7ec5da655acfd0ac3b06dca287b7b1984524419c35f01498a1fa389debd2dc62",
    ("operon-statistics", "1.5.0", "statistics.holm_adjust"):
        "4a6156d71e9f382755ff9dc48da8cfde8d4b76228d9c1cd8d6994fe6d2633d78",
    ("operon-statistics", "1.5.0", "statistics.jarque_bera"):
        "4d4ca55f3204a2e5398469c43d76d609da2263c537808e45c137c052f8d7c2b1",
    ("operon-statistics", "1.5.0", "statistics.kruskal"):
        "1701efd1f46fa290c0ac52b1e400a7ffa30ba2fc4327c0d8a8e27677db9c62d2",
    ("operon-statistics", "1.5.0", "statistics.levene"):
        "3fbab9302e23df675a66aa484770846a791e9905aab0924b2c1d7d36f3939db7",
    ("operon-statistics", "1.5.0", "statistics.mann_whitney"):
        "4316d4e782c80728392b093f69820c647808c01ccbd27e5ace079671cbd6a867",
    ("operon-statistics", "1.5.0", "statistics.mcnemar"):
        "d093f014847ed96f02afa5fe66857cb25d0a6c49294f5e5a6c91af6761f75f3f",
    ("operon-statistics", "1.5.0", "statistics.normaltest"):
        "4cbcb175f632895e9c06c90067e84ccb98ad83508d2234acdbd7224e31878af1",
    ("operon-statistics", "1.5.0", "statistics.sign_test"):
        "74f3525b93c2d1db40db2c6efafc93e92605fb0c5faca57aeebfce857f55f3a5",
    ("operon-statistics", "1.5.0", "statistics.ttest_independent"):
        "6431312fd572ca722cacd74906518273a4723acfdc295714da3cd624f6d76140",
    ("operon-statistics", "1.5.0", "statistics.ttest_one_sample"):
        "3fbe457f05a05a11778a53a44695d5e5f77a9d7f5ce7b4cc4c8148d3db1fbf45",
    ("operon-statistics", "1.5.0", "statistics.ttest_paired"):
        "cabc9ad252a58c5c3658254970ee9dcf8fedaa52cc1817309bd170d594e1ca2d",
    ("operon-statistics", "1.5.0", "statistics.var_test"):
        "21707804b3f79d914ee193f6d5b6fa1125da483a4db2df3d9a3ee0619771e685",
    ("operon-statistics", "1.5.0", "statistics.welch_anova"):
        "3a1adefad1c43651549beb1e9e73d84819d28fa90f9cca585b0b6c8768037dd3",
    ("tables", "1.4.0", "chart.bar"):
        "9f0ee532053481a0f69ae12707f77a29fad117fccd0d2e6105a82e391fa2f8c7",
    ("tables", "1.4.0", "report.summary"):
        "d68489de5d3301be0a08a64919a47e3a651c678fba57cbbc7e5c26c7105da2fa",
    ("tables", "1.4.0", "table.group"):
        "c5a5e0b2acb5b6b47aa74efff633b8af780621d0e9a6cf4df3e2900668b0f00f",
    ("tables", "1.4.0", "table.m49_region"):
        "1bb5fdd8f94db20e1c69edbae7c1bd3ac8286995f2cd9fb26129c10e8b94c05a",
    ("operon-partition", "1.0.0", "partition.adjusted_rand_index"):
        "24a89034d5f0126b9c7a765e15c79c63a6085d48b026a7feb4be975e1750a1cd",
    ("operon-partition", "1.0.0", "partition.fowlkes_mallows"):
        "44d3b1cedce028f2ff88c1db086efdc52cfcd5b4ec3d0a3445cbbd8953407a26",
    ("operon-partition", "1.0.0", "partition.homogeneity_completeness_v_measure"):
        "1e2d5ac9525b170c03f266690748c7a05b925f180207b914a53826510b0bea6b",
    ("operon-partition", "1.0.0", "partition.mutual_info_score"):
        "d98b2976b34fb3585c92634c6549aa8e415e857025e3ad1e4e2a4d6067042a88",
    ("operon-partition", "1.0.0", "partition.normalized_mutual_info"):
        "4cfd21e79b17330f6aa6f0156b844e890cccb2f347efbd436489cb7689c665b9",
    ("operon-partition", "1.0.0", "partition.pair_confusion_matrix"):
        "87437939db16ceb34e9084f42a0d5567e9f6eea79999c120b536371f03b44ced",
    ("operon-partition", "1.0.0", "partition.rand_index"):
        "1b68fe98824d0a39043d51bbbff5eb0aea62c851b928ba2d96b712041475e84a",
    ("operon-partition", "1.0.0", "partition.variation_of_information"):
        "b18fa50547cd2bb71860ed268c8949dbafd250340f5fd6e9a8110b3f1b35a3b7",
    ("operon-statistics", "1.4.0", "statistics.agostino_test"):
        "c1f1f1ddff8ba41dcbe525d0da45231fec72f46ae6aa01b61f8c12e1d7de2c08",
    ("operon-statistics", "1.4.0", "statistics.anova"):
        "19faf560cbada0fed7c6f7940bc09584ac91505d73580479d21327d629dd936d",
    ("operon-statistics", "1.4.0", "statistics.anscombe_test"):
        "7deda24392cb47a00bbec5d9c1d0dbff7636a3f4bfeeda46945ce5899d05fa65",
    ("operon-statistics", "1.4.0", "statistics.bartlett"):
        "daf8d339f0effb782638a6379325c6dad2d07e3078f200d4b8ffedf4b3da9fb8",
    ("operon-statistics", "1.4.0", "statistics.bh_adjust"):
        "7a5549b70442563cdbc2138089241cd0a06d6cd84c1fb642d49cb1a082fdb02c",
    ("operon-statistics", "1.4.0", "statistics.bonferroni"):
        "40b3ae79ca059a4d2350391056b5771feb49618909d20c866ae93df949bb302f",
    ("operon-statistics", "1.4.0", "statistics.by_adjust"):
        "18cd1b21095f3020cc74cd53bb34b26f67808f2c24ffbb2b6e279f8b86ad3864",
    ("operon-statistics", "1.4.0", "statistics.chi_square"):
        "da30a3d5b6a6d6d61e1d77d9535ab46f155e9e90621a77b696a7c0916729be8c",
    ("operon-statistics", "1.4.0", "statistics.fisher_exact"):
        "021783bba68dc74ae081f17d0866f824b1539de76605409bc35f7d04cf3c94f0",
    ("operon-statistics", "1.4.0", "statistics.friedman"):
        "218f15b5417dbbab2e76a468bab9ccc76eb9f5db224f0c2baa1b3e7c2e1819b8",
    ("operon-statistics", "1.4.0", "statistics.g_test"):
        "3c15bcc906d0df7b3bbcf64ea66ef0b205a5664a7c56db2b654f61f87757507f",
    ("operon-statistics", "1.4.0", "statistics.holm_adjust"):
        "e6268075515b88a0f1ec721ca6f4a8cc27066dd3a6157709c5a547d5d2585162",
    ("operon-statistics", "1.4.0", "statistics.jarque_bera"):
        "09574af67a399b213c24eb06d1deae42537adc80499ee93ddec8acb7f6595ddd",
    ("operon-statistics", "1.4.0", "statistics.kruskal"):
        "bf9111a4e6d8273b5609f6e6b3d5bcef659a7219b50475fb75660ceef38bc6cc",
    ("operon-statistics", "1.4.0", "statistics.levene"):
        "0a915335992155285557c3a54c5b0c2d7170ef87b599f9f0b326ab2b0a9dbf01",
    ("operon-statistics", "1.4.0", "statistics.mann_whitney"):
        "1472257a674dfda27ca10e2e3b75a3a20f9931e55f21c79f80db80105a9e4bda",
    ("operon-statistics", "1.4.0", "statistics.mcnemar"):
        "b3ccdfdb08e4075f9f633a4c845e825e103db67aa61faa8686b18858483c36b7",
    ("operon-statistics", "1.4.0", "statistics.normaltest"):
        "3f997cfc4d5b5bd83c294444e72c45e3c2bf656febe91050600ed81356febc78",
    ("operon-statistics", "1.4.0", "statistics.sign_test"):
        "bfff4aa256abd1ada014785435a31fc2a340615d7bbd7375b9784e2ac26f2fd5",
    ("operon-statistics", "1.4.0", "statistics.ttest_independent"):
        "a607218d288e91edd351efab5b17382284eb8f5d4e5b5b00bc59d2b4909e8199",
    ("operon-statistics", "1.4.0", "statistics.ttest_one_sample"):
        "36e25b467416610ac5ed77a5855c81f2117a77ae3fe4cade549d73939dd8b5a6",
    ("operon-statistics", "1.4.0", "statistics.ttest_paired"):
        "d4c93980c24b03ae2709f5a516a0e3124691605b738de7c0e22c1590380527a2",
    ("operon-statistics", "1.4.0", "statistics.var_test"):
        "7710736ab3cd647f27547c255b2ec99fabd0a83d620ea31c000af9da1b097ec7",
    ("operon-statistics", "1.4.0", "statistics.welch_anova"):
        "bc519c7125c26a35e1cd94c7d407a191c42ff420ea9b27baf8dc599b079ff270",
    ("operon-statistics", "1.3.0", "statistics.agostino_test"):
        "f24ed12fdc27feb693dab3325343d9a6888957669f998da98d786a3fab0b8549",
    ("operon-statistics", "1.3.0", "statistics.anova"):
        "e674f7bba0f4675aee78593ace6831bb6634ed12a4910a338877a832f3ae22f6",
    ("operon-statistics", "1.3.0", "statistics.anscombe_test"):
        "c9620c0fc982575293ec92851a4df8068fa21cd464afa96d4f0ff47335313291",
    ("operon-statistics", "1.3.0", "statistics.bartlett"):
        "1f3ba2ebd75f964cd25076835b1b872e73b5ba8d3fc9f6b9ec32c4461c08934a",
    ("operon-statistics", "1.3.0", "statistics.bh_adjust"):
        "321e36cc8b214607e5ad5713b374c9bf0e63f2c02efb68a240fba93c139cb3d0",
    ("operon-statistics", "1.3.0", "statistics.bonferroni"):
        "92f3a0639758dd836f3aacfb63d136cd5dacfda7a2c55a0cc87bd1435c9b418e",
    ("operon-statistics", "1.3.0", "statistics.by_adjust"):
        "5ea9ff52b0feea54d7acab3dad722b966ec5e55496eedbe5f79858b2fafcb74e",
    ("operon-statistics", "1.3.0", "statistics.fisher_exact"):
        "aab7261a121ec4f1e52e768c5bc4263b998dd4cf0a4574aac2fb54d24ce75d28",
    ("operon-statistics", "1.3.0", "statistics.friedman"):
        "0288c269e632521f630813dcc6cb603289e2a7369648e928ac7a70fcda35cbb0",
    ("operon-statistics", "1.3.0", "statistics.holm_adjust"):
        "138e3529c382759b009a5b9fd079262b6743ef6e66919c711dbcd2daff0fdbbe",
    ("operon-statistics", "1.3.0", "statistics.jarque_bera"):
        "12da31fc898bb864f908eb7d21b1f3bdd437c5500d857c74a59f8d7b07ab21f2",
    ("operon-statistics", "1.3.0", "statistics.kruskal"):
        "1cc249df5ab0e177b289faeb44b22505a20d46b39b150b8af51b37a233c1bfda",
    ("operon-statistics", "1.3.0", "statistics.levene"):
        "3063deada217beb765bbe48aec591fdef798d6b56670039de7fc7fbf06b18c4b",
    ("operon-statistics", "1.3.0", "statistics.mann_whitney"):
        "47ec4ff88550e00113085de8f63a1e44529d58bdf9c6733ca3396e0a2c97794f",
    ("operon-statistics", "1.3.0", "statistics.mcnemar"):
        "321487662dfd6be1fba7899ce8bbdfd7db074ced215d562bbd6d0938a7c997ac",
    ("operon-statistics", "1.3.0", "statistics.normaltest"):
        "5b2fedf80289aec945efcaad3b03aae884057253abcd9404cea1d8de9adddadd",
    ("operon-statistics", "1.3.0", "statistics.sign_test"):
        "6b0c7f383762bbc8e712231700bd2f4f42b158c0de3de4082851bcf9f2151edb",
    ("operon-statistics", "1.3.0", "statistics.ttest_independent"):
        "6a8fb41f66609fdf364bfb576e6888687246497c6d22e4e6d567fa6f68283e87",
    ("operon-statistics", "1.3.0", "statistics.ttest_one_sample"):
        "d8771aac46585ae243d00293d1cde75ce2151b9d1eb5d668799a80fd04161208",
    ("operon-statistics", "1.3.0", "statistics.ttest_paired"):
        "1d29d2dbd9d169fba619078fd81af4d6b400bb28ca94696bac42b16b76c7f7fc",
    ("operon-statistics", "1.3.0", "statistics.var_test"):
        "10850d2900f5eecbad650e01912bfcea86ac36e8fe440f346981618e6f2f4c21",
    ("operon-statistics", "1.3.0", "statistics.welch_anova"):
        "1d5820d51cce4a1ea63dfa011c436ebde17d274978d8333889fa9f6589a5c009",
    ("operon-statistics", "1.2.0", "statistics.anova"):
        "c21819e224f828921d073e7ba516e150f012530bff6cf1eff473f0dbbf8657ad",
    ("operon-statistics", "1.2.0", "statistics.bartlett"):
        "3a597037e1364652faa51700d1c8e783ed3d6b10c802d02524e15593d0103be7",
    ("operon-statistics", "1.2.0", "statistics.bh_adjust"):
        "fdabb523fcf6db39d115f4de1bd316c3129bce0e11009e1be503654499b2e98c",
    ("operon-statistics", "1.2.0", "statistics.bonferroni"):
        "64f46d002dd3017df8df25e017c9ea61b4403cedca41649fab04cdeda290b421",
    ("operon-statistics", "1.2.0", "statistics.by_adjust"):
        "5eb184be4d9afa75ccd9052eeea846a182e95bc9c5a164671b2e9043c8bf8e53",
    ("operon-statistics", "1.2.0", "statistics.fisher_exact"):
        "82d589912f6bb3ff2e5b737cab0211ca590b59c26f48c5eec4d8ccf624f367f3",
    ("operon-statistics", "1.2.0", "statistics.friedman"):
        "924a228bfbc77e650f7e1917a667d31d5613c5e4e3191876c2f3758ce6a124fa",
    ("operon-statistics", "1.2.0", "statistics.holm_adjust"):
        "51c2affb0c4f83510cd7731c9378976a7a3c46b02a5f9183d35df54c208b2e20",
    ("operon-statistics", "1.2.0", "statistics.kruskal"):
        "37f806f94f9e32618b43a8628b0812623c7b1db593b18824a81106b564928dea",
    ("operon-statistics", "1.2.0", "statistics.levene"):
        "4b9694a1b92ebeb397217947aeed2197ab8aed9556265b903c031364e6aa1515",
    ("operon-statistics", "1.2.0", "statistics.mann_whitney"):
        "1aa30cd302a636ef77e245b82711e0c470069d858f516b30e97fed4cac9ec9a3",
    ("operon-statistics", "1.2.0", "statistics.mcnemar"):
        "bf764c88513e38164e863d381a631672b11a09861c397baac31ca22200bda4fa",
    ("operon-statistics", "1.2.0", "statistics.sign_test"):
        "928f4413e0d14cdb0d38b22c2155e19265f279c421d9bfa2ff64aa941e9216f8",
    ("operon-statistics", "1.2.0", "statistics.ttest_independent"):
        "8d3eb7c96efb62b6dcd70406ed4b18a23855c9f8e625776ce816f853058cb57f",
    ("operon-statistics", "1.2.0", "statistics.ttest_one_sample"):
        "bb59500736cca351fc3dc104081467cca423939005cbcbc916cb99fa62d67d73",
    ("operon-statistics", "1.2.0", "statistics.ttest_paired"):
        "de0c42b867eb57011b60af8820b0df471d5de4d7102185d2a3016ecd98a1c3b6",
    ("operon-statistics", "1.2.0", "statistics.var_test"):
        "0eb6273d956f27f6394124957bfbd97035df595f3fc9a9eb81ec21b4b6b574c1",
    ("operon-statistics", "1.2.0", "statistics.welch_anova"):
        "9148dceec336ffc3c4ae952d1220a9dee2cd43475b27f2d9f2ddea372d7c5541",
    ("operon-statistics", "1.1.0", "statistics.bh_adjust"):
        "6c30b3c8377929b90b89a473c57b01952703dd1c3584b5b0484f97632b5761e6",
    ("operon-statistics", "1.1.0", "statistics.bonferroni"):
        "82575eb1d12b72b9fc546ebfc89c5be1a73dad7c6a486f6d72e02bd0b3d44470",
    ("operon-statistics", "1.1.0", "statistics.by_adjust"):
        "80e92a6eb903d9d0eb094dc9c6193b79a6eb64ca51a9031a801689a3d624ccfb",
    ("operon-statistics", "1.1.0", "statistics.fisher_exact"):
        "43d0dacac9484728b01214a866c5959ed4057d274345be10b046249e657f34d6",
    ("operon-statistics", "1.1.0", "statistics.holm_adjust"):
        "565ff578cbc269a58ac300d1091720b1f47e883cea2ef8ffb88d4ccc2c740641",
    ("operon-statistics", "1.1.0", "statistics.mcnemar"):
        "bb27185bdc5580ca4cf1372f701a0bfbef662863c0d7dbce321f8718c0cb1975",
    ("operon-statistics", "1.1.0", "statistics.sign_test"):
        "704847364af502db1b2dfe275c7ffb77762275bdbf7166d67c6238d73751bbfc",
    ("operon-statistics", "1.0.0", "statistics.bh_adjust"):
        "f8562c202b8e066d9178c614b391557047d447e930e79867c2cd6ebf09cf890c",
    ("operon-statistics", "1.0.0", "statistics.bonferroni"):
        "92339e730c43e988b5f81c4f39adddc7f26db3ca0541b55757fe24ab26e7f8b3",
    ("operon-statistics", "1.0.0", "statistics.by_adjust"):
        "eac0e276c618646f1327f564627ca2e5036358376123dc059a76a21040bd0dd5",
    ("operon-statistics", "1.0.0", "statistics.holm_adjust"):
        "933ee3b5410202ee85a80833818983d6b24e6061b47b168a4fbc3f9aae305b9d",
    ("operon-matrix", "1.2.0", "matrix.cpm"):
        "08a905589ee2079a7dbd370957078664c261bbe0055880ef7847c09ef0b98662",
    ("operon-matrix", "1.2.0", "matrix.read_mtx"):
        "598e7bf807824f359a4955ff6943c46c744152e8758cfdbb9dc36d680eb8f9e6",
    ("operon-matrix", "1.2.0", "matrix.score_difference"):
        "371cfc407932428725b4dca940b7496f862edf937925f73ce4814abc8fb62353",
    ("operon-matrix", "1.2.0", "matrix.select"):
        "3ca82e4154678e4971f96de11b5691f804b245fa2fb8832043dbb02a11a0a763",
    ("operon-matrix", "1.2.0", "matrix.to_mtx"):
        "17f0e9f54c591843ce5a497c6100582a33f09574508ea06fe89d176d788c6519",
    ("operon-matrix", "1.1.0", "matrix.cpm"):
        "3016629ccf55e37c276c1a9d5d0ae666ff865586cb8ce2f829b969175ade8308",
    ("operon-matrix", "1.1.0", "matrix.score_difference"):
        "5083c6709dc3e7a3912e07b199a824f6fc49df04ba8705f8ddc36816ddd0e3c9",
    ("operon-matrix", "1.1.0", "matrix.select"):
        "403e19d53fd59318d5fab438cae7c40f26313b585c2b6f681f5670cfd228c31d",
    ("operon-matrix", "1.0.0", "matrix.score_difference"):
        "44af0554c7c366165d74570aa2f9a85786e9cdea31eb67515fd1221688413610",
    ("operon-matrix", "1.0.0", "matrix.select"):
        "682073bb7baf04501a1df36ca60187696ea3da72d1bf3fc84d04de5fe082d497",
    ("operon-seed", "2.6.0", "operon-seed.describe"):
        "9dc5bdfd68885d2fb5cbb7c7584c3a72ba96b44aab31d80f1ecbb7bd850f413b",
    ("operon-seed", "2.6.0", "operon-seed.impute"):
        "2f49a60a355653e71f647273ef7ab251fa1d07c5f4410e42448395286e18bab0",
    ("operon-seed", "2.6.0", "operon-seed.log_transform"):
        "a76e1202fc3a1519f3313bbf6ef7603c4e351a68af511322ebcf96aba2fa6397",
    ("operon-seed", "2.6.0", "operon-seed.min_max_scale"):
        "109836102386d9a8cc4cc89d83feced37511f2a4015b6ae2074b8220a6ed8b7f",
    ("operon-seed", "2.6.0", "operon-seed.missing"):
        "548f5b6b41b2211e84246fb67eaa3fe6d7fd2126400ecb3fe2c2fa33b6e1f6bb",
    ("operon-seed", "2.6.0", "operon-seed.rank_transform"):
        "b9409066dfc50b84a3552b1c312ca2b6194bd4e28947059543f5627eee389883",
    ("operon-seed", "2.6.0", "operon-seed.read_table"):
        "9cab15fd872100c7ff8a38b03d7eedac79cddf88afcff926999a7e911f791259",
    ("operon-seed", "2.6.0", "operon-seed.robust_scale"):
        "896f6002c46fcf94569ae74d2490ce07fbcf75b81f06c45ea135283e84e07b67",
    ("operon-seed", "2.6.0", "operon-seed.scale_features"):
        "e8ce3aaed849256b36d530fdafb8953259cc64ddfa487a1eaeebd510ecb2b23e",
    ("operon-seed", "2.6.0", "operon-seed.softmax"):
        "acc33e59c57fb56e9a2b9cca68a22d457b3a71779cb3323a1275f6b347558587",
    ("operon-seed", "2.6.0", "operon-seed.to_csv"):
        "45ef3916c41278db0adeeb97365f30c6381748538149e12a6ec625ed0b07d98f",
    ("operon-seed", "2.6.0", "operon-seed.transpose"):
        "e26903b595e689bcc46f3e8735d4a17aaae66902fabb097d4e8bff3fb5d99c07",
    ("operon-seed", "2.6.0", "operon-seed.winsorize"):
        "376e423b22ea56175ec1d6d7b2eb63bd6cd88284239aea9a59ae69a236f6236e",
    ("operon-seed", "2.6.0", "operon-seed.zscore"):
        "b437ce24367ec916e9fdc9b3ccb65a4fafd9dd9beb5845b834fa6bcf031e8ac9",
    ("operon-spatial", "1.3.0", "spatial.agreement"):
        "92bc7315954a2730a2bcbb308d8313334eb1e672faeee1b00d7c1b4d2061a551",
    ("operon-spatial", "1.3.0", "spatial.neighbors"):
        "c474649f3143dacb42d08da28f80a8a9ce3b07237ad327ec0a111b94968a0f46",
    ("operon-spatial", "1.3.0", "spatial.normalize"):
        "f3d474783c6c046affc1d8a9302675c27e889c4941336e5eb1316e183216d7fe",
    ("operon-spatial", "1.3.0", "spatial.partition"):
        "0cb1beeee31e9eb5ca7e6e8153387c5da7bc7ca603b109341aad91bdd84b103d",
    ("operon-spatial", "1.3.0", "spatial.read_reference"):
        "d07189a023c4b7028a784f532c018684a61294e584f69dbc89e1599cb4c72655",
    ("operon-spatial", "1.3.0", "spatial.smooth"):
        "420ed4b5bb62f93cb1a02e3a5c2da1e2f80959724fabf2d6b4b1992e22ad86e0",
    ("tables", "1.3.0", "chart.bar"):
        "f6f112ad3896bcdc2b02330bc22dd7e83c462924e450d3eda64d72800f135a12",
    ("tables", "1.3.0", "report.summary"):
        "20f2fa2ee69b04d240a7afa328e507e706fc59f1f576c5761fd6d26590c89d84",
    ("tables", "1.3.0", "table.group"):
        "06cc5a708fc30df65c82628311559b366aa3f1804c689030f3b8fb2b478cc901",
    ("tables", "1.3.0", "table.m49_region"):
        "043146869282f1924d1f00a7b4e6dfd93b15579a7fc8ab207513565861f52bde",
}
RELEASES = {identity[:2] for identity in _REVIEWED}
COMPANIONS = ("operator.json", "operator.md", "asset-plan.json", "validation.json")


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _object(raw):
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_fields)
        if type(value) is not dict:
            raise ValueError("Expected an operator file object")
        canonical(value)  # Reject non-finite numbers and invalid Unicode throughout the file.
    except (RecursionError, OverflowError) as exc:
        raise ValueError("Invalid operator file contents") from exc
    return value


def source_digest(source):
    raw = (canonical({"entry": source.entry, "files": source.files})
           if isinstance(source, SourceTree) else source.encode())
    return sha256(raw).hexdigest()


def _text(value):
    return type(value) is str and value.strip() and "\0" not in value


def _number(value):
    return type(value) is int or (type(value) is float and math.isfinite(value))


def _difference(left, right):
    if _number(left) and _number(right):
        if type(left) is type(right):
            difference = abs(left - right)
        else:
            try:
                difference = float(abs(Fraction(left) - Fraction(right)))
            except OverflowError as error:
                raise ValueError("Validation difference is out of range") from error
        if not _number(difference):
            raise ValueError("Validation difference is out of range")
        return difference
    if type(left) is list and type(right) is list and left and len(left) == len(right):
        return max(_difference(x, y) for x, y in zip(left, right, strict=True))
    raise ValueError("Expected equally shaped numerical comparisons")


def _case(case, metadata):
    fields = {"reference", "input", "parameters", "expected", "observed", "metric",
              "tolerance", "deviation", "conclusion", "scope", "limitations"}
    if type(case) is not dict or case.keys() != fields:
        raise ValueError("Missing or unexpected validation case fields")
    ref, dataset = case["reference"], case["input"]
    if (type(ref) is not dict or ref.keys() != {"implementation", "version"}
            or not all(_text(v) for v in ref.values())
            or type(dataset) is not dict or not _text(dataset.get("source")) or len(dataset) < 2
            or not _text(case["scope"]) or not _text(case["limitations"])):
        raise ValueError("Incomplete validation reference, input or scope")
    inputs = {k: v for k, v in dataset.items() if k != "source"}
    ports = metadata["inputs"]
    if inputs.keys() == {"inputs"} and isinstance(inputs["inputs"], dict) and (
            ports.keys() != {"inputs"} or "inputs" in inputs["inputs"]):
        inputs = inputs["inputs"]
    if not ports.keys() <= inputs.keys():
        raise ValueError("Missing validation input ports")
    from .interpreter import _validate_form

    for port, kind in metadata["inputs"].items():
        if kind == "form":
            _validate_form(inputs[port])
        elif kind == "text" and type(inputs[port]) is not str:
            raise ValueError("Expected a validation file input")
    _check_params(case["parameters"], metadata["parameters"], metadata["operator_id"])
    limit, actual = case["tolerance"], case["deviation"]
    if any(not _number(x) or x < 0 for x in (limit, actual)):
        raise ValueError("Invalid validation tolerance or measured deviation")
    left, right = case["expected"], case["observed"]
    if case["metric"] == "exact" and limit == 0:
        if any(x is None or x == "" or x == [] or x == {} for x in (left, right)):
            raise ValueError("Missing reference or observed output")
        measured = int(canonical(left) != canonical(right))
    elif case["metric"] == "max_abs":
        measured = _difference(left, right)
    else:
        raise ValueError("Invalid validation metric or tolerance")
    if measured != actual or case["conclusion"] != ("pass" if measured <= limit else "fail"):
        raise ValueError("Validation result differs from the recorded comparison")


def check(key, pair, raw):
    metadata, source = pair
    evidence = _object(raw)
    if (evidence.keys() != {"operator", "source_sha256", "metadata_sha256", "cases"}
            or evidence["operator"] != operator_ref(key) or key != _identity(metadata)
            or evidence["source_sha256"] != source_digest(source)
            or evidence["metadata_sha256"] != sha256(canonical(metadata)).hexdigest()
            or type(evidence["cases"]) is not list or not evidence["cases"]):
        raise ValueError("Missing or mismatched operator validation evidence")
    try:
        for case in evidence["cases"]:
            _case(case, metadata)
    except (RecursionError, OverflowError) as exc:
        raise ValueError("Invalid operator comparison") from exc
    from .interpreter import PUBLISHED_IDENTITIES

    if key in PUBLISHED_IDENTITIES and sha256(raw).hexdigest() != _REVIEWED.get(key):
        raise ValueError("Validation evidence differs from the reviewed operator release")


def bind(metadata, source, measurements):
    """Attach the release identity only after checking the recorded source digest."""
    key = _identity(metadata)
    document = _object(measurements)
    if document.keys() != {"source_sha256", "cases"} or type(document["cases"]) is not list:
        raise ValueError("Expected original operator measurements")
    for case in document["cases"]:
        if "conclusion" not in case:
            case["conclusion"] = "pass" if case["deviation"] <= case["tolerance"] else "fail"
    raw = canonical(dict(document, operator=operator_ref(key), metadata_sha256=sha256(canonical(metadata)).hexdigest()))
    check(key, (metadata, source), raw)
    return raw


def check_files(key, pair, files, *, definitions=None):
    """New deliveries require a complete declaration even if all companion files agree."""
    validate_declaration(pair[0])
    _check_contents(key, pair, files, definitions=definitions)


def _check_contents(key, pair, files, *, definitions=None):
    """Verify original bytes without granting admission to historical operators."""
    from ..assets import AssetError, library_files, plan

    metadata, source = pair
    try:
        if canonical(_object(files["operator.json"])) != canonical(metadata):
            raise ValueError("Operator declaration disagrees with library index")
        documentation.check(key, metadata, files["operator.md"].decode("utf-8"),
                            {} if definitions is None else definitions)
        check(key, pair, files["validation.json"])
        acquisition = plan.validate_plan(_object(files["asset-plan.json"]))
        if acquisition["source"] != {"type": "operator", "operator": key[2]}:
            raise ValueError("Asset plan belongs to another operator")
        if (acquisition.keys() - {"schema", "source", "entries", "plan_id", "created_at",
                                  "platform", "manifest", "bytes_total"}
                or acquisition.get("platform", "any") != "any"
                or any(item["platform"] != "any" for item in acquisition["entries"])):
            raise ValueError("Expected portable operator acquisition instructions")
        library_files._project(metadata, acquisition["entries"], frozen=True)
    except (AssetError, KeyError, TypeError, OverflowError, RecursionError) as exc:
        raise ValueError("Invalid or missing operator files") from exc


def directory(entry):
    stem = entry.removesuffix(".py")
    folder, _, name = stem.rpartition("/")
    return folder if name in ("operator", "__init__") and folder else stem


def companions(payload, entry):
    folder = directory(entry)
    return {name: payload[f"{folder}/{name}"] for name in COMPANIONS if f"{folder}/{name}" in payload}


def check_release(manifest, payload, *, creating=False):
    """Check the same snapshot being packaged, installed or made available."""
    from ..libraries.manifest import operator_entries
    from .sources import collect

    library = manifest["library"]
    release = library["name"], library["version"]
    supplied = {path for path in payload if path.rsplit("/", 1)[-1] in COMPANIONS}
    # Earlier distributions could include standalone acquisition plans.
    if not creating and release not in RELEASES and supplied <= {"asset-plan.json"}:
        return
    entries = list(operator_entries(manifest, payload))
    modules = {entry for _, entry, _ in entries}
    required = {f"{directory(entry)}/{name}" for entry in modules for name in COMPANIONS}
    if (len(required) != len(entries) * len(COMPANIONS) or supplied != required
            or any(p.endswith("asset-plan.json") and p not in required for p in payload)):
        raise ValueError("Missing, shared or unexpected operator files")
    definitions = {}
    for metadata, entry, _ in entries:
        key = _identity(metadata)
        source = collect(entry, payload, assets=metadata["assets"], other_entries=modules)
        files = companions(payload, entry)
        check_files(key, (metadata, source), files, definitions=definitions)


def asset_sources(metadata, files):
    from ..assets.library_files import _project, _merge

    entries = _object(files["asset-plan.json"])["entries"]
    result = {}
    for name, (size, alternatives) in _project(metadata, entries, frozen=True).items():
        _merge(result, name, size, alternatives)
    return result


def details(files):
    """Expose delivered originals on inspection, without looking up a newer release."""
    if "validation.json" not in files:
        return {"validation": None}
    return {
        "documentation": files["operator.md"].decode("utf-8"),
        "asset_plan": _object(files["asset-plan.json"]),
        "validation": _object(files["validation.json"]),
    }
