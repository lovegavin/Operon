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
    ("operon-bivariate", "1.0.0", "bivariate.kendall"):
        "fb83ee3ba29f0c99e028ae2548a261bec5f7f7e6ff24e72a60df4598d764f00b",
    ("operon-bivariate", "1.0.0", "bivariate.ols"):
        "94b544cef2dce41e0a47093455f29204f7d57838851983d120bdb98588d4e3e0",
    ("operon-bivariate", "1.0.0", "bivariate.pearson_r"):
        "8fe45d63ae0b48cc26252c82451537e71f858fdb22b2a5bead5cf2b577a5d986",
    ("operon-bivariate", "1.0.0", "bivariate.siegel"):
        "341f7a05a7d528a655a96e5618a3e33dddcb2be34905de6ba2aa7c503d07f9c7",
    ("operon-bivariate", "1.0.0", "bivariate.spearman_rho"):
        "9b6ec4194a858e1f4c078681836bf27c4649b444c73a3c278048b1a2ed879d53",
    ("operon-bivariate", "1.0.0", "bivariate.theil_sen"):
        "d44f0a4f668778638332547beca4589c8ff25742bd0902759f72ca08997e8d08",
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
    ("tables", "1.4.2", "chart.bar"):
        "329aeb86750fe672b845f653f4a29a44bfee72b44a84941bc23432afbe5b76b4",
    ("tables", "1.4.2", "report.summary"):
        "d5e48529be604a009adf1aa914c4a1b6ea5bb87c98f18057f5248f0223b0788c",
    ("tables", "1.4.2", "table.group"):
        "09b4135ef9862f10ece8629d88434657878721e21e652db23c3bbfe4f7190d44",
    ("tables", "1.4.2", "table.m49_region"):
        "83f911007fa8573a56d728bf41fa1b38f210eb0ea56b3371a1b865fb6f75b34e",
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
    # Renamed libraries retain the exact reviewed sources and comparisons (docs/protocol/operator.md).
    ("operonai-agreement", "1.0.0", "agreement.bhapkar_test"):
        "b5440b3806d0e398b70cd4c05160eff43d22f2990e7a3b13c9b057409c25ff85",
    ("operonai-agreement", "1.0.0", "agreement.cochran_q"):
        "4e4378eec9d373724ce798c8493de7ba2fca2c1b213309fcd950717b5c8a5199",
    ("operonai-agreement", "1.0.0", "agreement.cohens_kappa"):
        "2f8ed169915afb97cd35bbc13aff624ba2e49360c34032fb91a08b03f8377eb8",
    ("operonai-agreement", "1.0.0", "agreement.fleiss_kappa"):
        "0a2755239d68449c7a52ee17a7322c058687dea43b1a3eb9fc773b69010b5c71",
    ("operonai-agreement", "1.0.0", "agreement.stuart_maxwell_test"):
        "94bb47934d914c075656668683104fb4632fa5991a1599c5527728d073a796aa",
    ("operonai-alignment", "1.0.0", "alignment.join"):
        "49a939662d653787803fbfb304da4d09f4232faba7e7ad978cb36e6fe75e2759",
    ("operonai-annotation", "1.0.0", "annotation.expand"):
        "1a11af18ff802b03ca0990c492beaefc7df0314be947017767b768da2a396c21",
    ("operonai-association", "1.0.1", "association.cramer_v"):
        "a1feaa9a86ebc7be57bfeb7d354d512e8534cde108ea2780f11b34a600b80cfc",
    ("operonai-association", "1.0.1", "association.kendall_tau_b"):
        "7acf6ee41359f71e37c935d8e4863153db946287e20c90a4f1f8fcf1563f7b9c",
    ("operonai-association", "1.0.1", "association.pearson_contingency"):
        "ea61626f83560888f8dfbe254d079c054812dee696b12689dd417070d6110d77",
    ("operonai-association", "1.0.1", "association.somers_d"):
        "4ecd65c0999b6595abff46fa33d2721705f3fa32e9ca9de1513af9e1754fab06",
    ("operonai-association", "1.0.1", "association.tschuprow_t"):
        "24b1769932763ba2b3ca80d3a1a70f5a0a6335349e6046516f4ac3ad99d26eed",
    ("operonai-binomial", "1.0.0", "binomial.interval"):
        "375ddbd3116e12f820a2e29b1ca391ff71df45759f0f3e6704d6fe9bc22cee27",
    ("operonai-bivariate", "1.0.0", "bivariate.kendall"):
        "80fa889b71deb3253142a1cd2cd5b502e8e3afa3b0ffa5b9baa8ee786becffdd",
    ("operonai-bivariate", "1.0.0", "bivariate.ols"):
        "d7c94fe992b28cdc9cd8d11375699c0bdbaf6d57fa3ce1f66e6a0ad899d1ef42",
    ("operonai-bivariate", "1.0.0", "bivariate.pearson_r"):
        "969f92db2308ca1c35aa31a032b5ef34e35a642b5e3631db7bae59010842b05c",
    ("operonai-bivariate", "1.0.0", "bivariate.siegel"):
        "860a93fc1a10791ac859e7c5cbfc94a7c53ff5159d265ba53c3a77d89c8907e3",
    ("operonai-bivariate", "1.0.0", "bivariate.spearman_rho"):
        "86205a5b7fa8d87da76df5dbd707f3e5b10cb62338577e7fedf1839f5d2dba08",
    ("operonai-bivariate", "1.0.0", "bivariate.theil_sen"):
        "7bcdb0cc2ca957ff79c58ee5d515e1a2810fc341c845785cac9aacad27cd1ce3",
    ("operonai-calibration", "1.0.0", "calibration.calibration_curve"):
        "67d62ce1df23499d4e607eb0945fb337ef65a73d10bfba05f3b3ab8aca887102",
    ("operonai-calibration", "1.0.0", "calibration.calibration_slope"):
        "6a5b5d812fb92986becdd87ddbd931591b56115c4b48741e4230e9ac482c9af9",
    ("operonai-calibration", "1.0.0", "calibration.hosmer_lemeshow"):
        "9aa91b7c8303e940eaff7a941e2c99f2b0ecca8542e859e3273308297498712c",
    ("operonai-classification", "1.0.2", "classification.classification_metrics"):
        "6d4f6b8211425c62d0d19e2cb74eb825f2f873212489f6e193913fd4ae934043",
    ("operonai-classification", "1.0.2", "classification.decision_curve"):
        "f4b24819e72ecc00867ac9f3a63bd0136759e51da97eea70d5d68ace01f9b898",
    ("operonai-classification", "1.0.2", "classification.delong_auc"):
        "756ddd54506a4b61faf8430395a7144ea55a8d3529116e09fa3f68157f0db486",
    ("operonai-classification", "1.0.2", "classification.precision_recall_curve"):
        "98d4d4d8f9738a7ecae60960eedb20df1e596712a4a6a131881824711e7e1f24",
    ("operonai-classification", "1.0.2", "classification.roc_comparison"):
        "ae1a4122bc2c0d472deb32d05dc9dfd205bac47cf7d983d1dede80041d33513b",
    ("operonai-classification", "1.0.2", "classification.roc_curve"):
        "b0456717d650e2ad326ed022e550d478a91ccc191d59044a1e27719a1a1a5f51",
    ("operonai-classification", "1.0.2", "classification.youden_index"):
        "29174ff87962bdddf093d914aa50e7befdea9befc506d7dd18f69cedaf0fb438",
    ("operonai-diagnostics", "1.0.0", "diagnostics.breusch_godfrey"):
        "dcfc1b8eccc460cc08752404b24ef430a734c51be30e94e71a1a6a3e9dc1dc7e",
    ("operonai-diagnostics", "1.0.0", "diagnostics.breusch_pagan"):
        "1f726fb25b8ad15564870f79c95959a69515c1c1f5fd99a751622873289f0a44",
    ("operonai-diagnostics", "1.0.0", "diagnostics.reset_test"):
        "92155843e2019d925a1981f5074419bfc8c67fd9ffcd59d11aada5be477078a6",
    ("operonai-diagnostics", "1.0.0", "diagnostics.white_test"):
        "333b2a04686dd926f5c9e978d585825cc1b8b77a14372498d9d2dbf86ebae8f7",
    ("operonai-forecast", "1.0.0", "forecast.binary_set"):
        "c95600b03738b5aed13146985649b8283c85bd17d27a95d5f0048e1bc14344a4",
    ("operonai-forecast", "1.0.0", "forecast.changepoints"):
        "f7c032a34069560b9d59facffad303eeb9545367b8228a63ed5b24e39c997a8b",
    ("operonai-forecast", "1.0.0", "forecast.interval"):
        "900b2e9de0a6f36dc4960287f5c8628e921298a9505d99ab719705a189e57862",
    ("operonai-forecast", "1.0.0", "forecast.local_level"):
        "b32ea8d639d1ab0270dde54bb908f742ac56af81e7f04807ec789362bdbd064e",
    ("operonai-forecast", "1.0.0", "forecast.viterbi"):
        "465c2705b6bfd0d51a8fa6ecde032e78e1ff14bca6e11b24c79850cee56c7b6a",
    ("operonai-glm", "1.0.0", "glm.gamma"):
        "edcec00010dabd3d5a6aad89c508a0d08ce99525449ec476bbab8723baca235f",
    ("operonai-glm", "1.0.0", "glm.inverse_gaussian"):
        "39994b5e7efcaae567a2506c524ab8132de31709998793fa0b508d921ad7ea5a",
    ("operonai-glm", "1.0.0", "glm.negative_binomial"):
        "e7c54f6598341a4f3edee16afb73881c6856d8e27a996457729f3aaa50ab9f1e",
    ("operonai-glm", "1.0.0", "glm.poisson"):
        "3e59784cd9d8f3eb72fab062a62db5908a0a4bb9800322d66afe7d68bb922e40",
    ("operonai-grayscale", "1.0.0", "grayscale.otsu_mask"):
        "21fd5922723da6d0626c98f4787c49e64408d365cf54d2c8370ee2110e1c7a85",
    ("operonai-influence", "1.0.1", "influence.cooks_distance"):
        "e950c007f1a9bb0717e8dc07c23a56b67e5cc20c3e535c4c66dc4b6f8c9fe39d",
    ("operonai-influence", "1.0.1", "influence.covratio"):
        "897d5df69aab7503227e83e9a413a8dcf5047a605946e98294afee9446c05599",
    ("operonai-influence", "1.0.1", "influence.dfbetas"):
        "150db58d31a87122b4f4f3ca68b7e2a4343b5ac7de4fa692b4550c16b97b8c6f",
    ("operonai-influence", "1.0.1", "influence.dffits"):
        "2ad84c0af4ce6e8d153b32856ba14889819269f03bde34b3265fae3edc6ddefc",
    ("operonai-influence", "1.0.1", "influence.leverage"):
        "c44765360a13dc6010f018c8f759ff5b00b6aad4232f8f3fd1522e3fef4b74d8",
    ("operonai-influence", "1.0.1", "influence.press"):
        "1aad598aac5bf25b85cf11c949d476cc6b6d98ed713697d003274d1e4cb9d2fb",
    ("operonai-influence", "1.0.1", "influence.standardized_residuals"):
        "59a760a2a2c8dd0235d659c9bdee3adfdaae9b03339bbb5b8392f552533169f8",
    ("operonai-influence", "1.0.1", "influence.studentized_residuals"):
        "8b2b58cbdf7e2f62c65a9b6f51bf45a6ebe4d6874f972d566ce45398e456d1ad",
    ("operonai-matrix", "1.3.1", "matrix.cpm"):
        "867ac7ade19e4e9d6664b7b278205dd177893a34eaf24cd0bfe63da244062caf",
    ("operonai-matrix", "1.3.1", "matrix.read_mtx"):
        "10630f70eb604accb3e1e3bfc3d0e0b5852526c6c252a88325a27a2fa8d67979",
    ("operonai-matrix", "1.3.1", "matrix.score_difference"):
        "438d626117b1d7ca86274e350ff4a2afa125677b041333b382b71a01ef01563d",
    ("operonai-matrix", "1.3.1", "matrix.select"):
        "83b1cd0439382853f11e0e5ce4c2cc03b1d6c324a0596fed0f594d1d51422bfc",
    ("operonai-matrix", "1.3.1", "matrix.to_mtx"):
        "88aab6c81655d8f0e1198915bafc707ec51f4aaacd1a6df26fcacc78ea94e2a6",
    ("operonai-partial", "1.0.0", "partial.pearson"):
        "1d2e98bd23401e28e0209814287cf04bb41ea1dead73202baf437643ea351c04",
    ("operonai-partition", "1.1.1", "partition.adjusted_rand_index"):
        "06affc5be014556e3fef99ba56c6e60d153fbf491e7eccf08df0a28e6217f2ef",
    ("operonai-partition", "1.1.1", "partition.fowlkes_mallows"):
        "3c1498694b380fc7954819ce1d315f4df7ee7d7c3b161fafcf42816142eec2fe",
    ("operonai-partition", "1.1.1", "partition.homogeneity_completeness_v_measure"):
        "f110ff5b0edb943b8392b18b5e563eb97f3a7b4a456fbc4ae6c9d137beea1c2b",
    ("operonai-partition", "1.1.1", "partition.mutual_info_score"):
        "acb75c05b0a312e7d8ae07c52ab1fcee1781e745e94e86fa15283af0e7e24698",
    ("operonai-partition", "1.1.1", "partition.normalized_mutual_info"):
        "d1682131061485e4ac8cb73904d385bc4a2d7a48910eb4c51c835dcc860a70a0",
    ("operonai-partition", "1.1.1", "partition.pair_confusion_matrix"):
        "fae849530967b9dab2bb407430af146fc697546e60cdffb3ecf3f3a7cf8c1fc0",
    ("operonai-partition", "1.1.1", "partition.rand_index"):
        "8bc0bc9a1ea2f1690f363d628f912bc661065661460687f15f7a6af989cc1bcb",
    ("operonai-partition", "1.1.1", "partition.variation_of_information"):
        "d02a153f6fe794c6f08f17495fc205a1134947dd8880178aecf8c19697c25d5a",
    ("operonai-posthoc", "1.0.0", "posthoc.conover"):
        "4c29dfd2ca7b2620fc0bfad60cda757b54b92182c4430718a6089d75c045cf5d",
    ("operonai-posthoc", "1.0.0", "posthoc.dunn"):
        "2081e22ac84e8c31536ff05b41607bed3d0792156893640ab300e61dde125121",
    ("operonai-probability", "1.0.0", "probability.correction"):
        "4d76599123dba54d6409ae156deec957a9cb67fb61e8e8703c53a323bff5f7f6",
    ("operonai-probability", "1.0.0", "probability.fisher_combined"):
        "ae8b7c74bdecb8480110c96f38e0d2038a98bc3e66731119641d282780bece5d",
    ("operonai-probability", "1.0.0", "probability.storey_qvalue"):
        "61cfe746c0873bd3d5e0d012aa66904e594ba8b143dbe65aec5f9b4a4b86d538",
    ("operonai-seed", "2.7.1", "operonai-seed.describe"):
        "f966cc5b8db25648df4c1838a562945811230e746191fa2a67133135751e5545",
    ("operonai-seed", "2.7.1", "operonai-seed.impute"):
        "2ffe554fc5aac39583ad0ca3e0d6b023693b8a50a76744c4b9405e50bb53fc5f",
    ("operonai-seed", "2.7.1", "operonai-seed.log_transform"):
        "99c6df456b6d04664b7f2f74c0a4c4fc037cef10cd008bc4312587d34c655c08",
    ("operonai-seed", "2.7.1", "operonai-seed.min_max_scale"):
        "574cf0edeaaf62b93d3b375d785b67b39922e644cd39e05d5cf744f0746bba4e",
    ("operonai-seed", "2.7.1", "operonai-seed.missing"):
        "2fa5705de8903a1eaa3204a0bfb4511c275c7e2e9ffc5f2fb23a9fe4016f725e",
    ("operonai-seed", "2.7.1", "operonai-seed.rank_transform"):
        "95bb9f284a99d8e3f7088ad71f3dc9556fdb9199f7add7f8c22fd512508c3cdc",
    ("operonai-seed", "2.7.1", "operonai-seed.read_table"):
        "e486d9669905354ef07b956149ba62618084f10089a10b22dc60c84ad25326d7",
    ("operonai-seed", "2.7.1", "operonai-seed.robust_scale"):
        "45dfe0507a57bf1b1bb187cb720f1edcdd964447f35f8a771a885cdfed596232",
    ("operonai-seed", "2.7.1", "operonai-seed.scale_features"):
        "62f0a2c94595f5722654c0f9f529e55cb1ac700f355a1c75ea641d2cd1ff45d8",
    ("operonai-seed", "2.7.1", "operonai-seed.softmax"):
        "408f354ad088a7a39927fb578c511d68a1fa9a4cc30301c268a24e59b15f9a29",
    ("operonai-seed", "2.7.1", "operonai-seed.to_csv"):
        "cba195152489eadbc8c6a8893858554ddceb4c1d79ddcf278068ed2bbb096cf1",
    ("operonai-seed", "2.7.1", "operonai-seed.transpose"):
        "8c5b1b0b07b4a587ec7de0662f4c471bcb67a6a4949312123cde418ccde0e2be",
    ("operonai-seed", "2.7.1", "operonai-seed.winsorize"):
        "41a0856666dcda99264ab807f5f246b00cb282708f74d75af7a0b2883ace07a1",
    ("operonai-seed", "2.7.1", "operonai-seed.zscore"):
        "462b02626ceb65e900181c5ddfff5b0eeed12a734e6645abbbcee609e84d1919",
    ("operonai-similarity", "1.0.0", "similarity.sample_matrix"):
        "5de71afd3f8c52aee91a036e37a84c47e99721318bdedc8e604150429f8647de",
    ("operonai-spatial", "1.4.1", "spatial.agreement"):
        "655aa8756d2ce2b3851e1c6e45ef230ff52c23858120d47c4f6a0ce46b7aabd4",
    ("operonai-spatial", "1.4.1", "spatial.neighbors"):
        "a59972f99668c607cff8d3abb6828ba4f96ebb4482359ed371501d3a62fac842",
    ("operonai-spatial", "1.4.1", "spatial.normalize"):
        "948de73f07433d3b38e980e2cfae07215a0f6a7199d0a013913a909d3f97e002",
    ("operonai-spatial", "1.4.1", "spatial.partition"):
        "87c2fdbb629ec42ca02bfc00d04c36d1772cbc4d378e4967bafcfd6ace5d9c68",
    ("operonai-spatial", "1.4.1", "spatial.read_reference"):
        "d0970c5a04da12fdcb383c7693bc77ab3b3c40359859f997e80ece8bb3d9986b",
    ("operonai-spatial", "1.4.1", "spatial.smooth"):
        "c72b6379f9be49bf36990c91bc8314c8cdddcb1046523e7694b26d41235830e2",
    ("operonai-statistics", "1.5.1", "statistics.agostino_test"):
        "aecd09b520314daa7f45e82731f41e41c98b66c8971dd06956e8af3d80a452b8",
    ("operonai-statistics", "1.5.1", "statistics.anova"):
        "fd2a529077858ee8447e64578e0116c27f9e4c6dcacb04cfb13f60fe3e091f9f",
    ("operonai-statistics", "1.5.1", "statistics.anscombe_test"):
        "7936b7fbfc0f64f985b6f2e6e13d5b7aa8164f98830226c62838b86cb4b0068f",
    ("operonai-statistics", "1.5.1", "statistics.bartlett"):
        "52cb733955b8053de86397d130b922733b16529f0af69758d9dc7db07a4b22fc",
    ("operonai-statistics", "1.5.1", "statistics.bh_adjust"):
        "a64e2e498a646f5fea7f2f94749d1c9d7211065a6977c5e583bfd29e294f07ea",
    ("operonai-statistics", "1.5.1", "statistics.bonferroni"):
        "b7c632746c689135be565bd8f9c593f5c7e86cad20569d21f969d08b838eb731",
    ("operonai-statistics", "1.5.1", "statistics.by_adjust"):
        "ade3eae74a437bace0ddd6d497fd3e0718174409b1b759d5230590570e124853",
    ("operonai-statistics", "1.5.1", "statistics.chi_square"):
        "b4ee79b7606aea0ee207a732649d3d774a937abd8981e8916bcce24c56441d12",
    ("operonai-statistics", "1.5.1", "statistics.fisher_exact"):
        "e6c2515be48ebc09f70ef5761fefb8e036a71a38cc898af9f69d9112ab65225f",
    ("operonai-statistics", "1.5.1", "statistics.friedman"):
        "c50a972df1e746ca5c8028ced2d5bb44982c2942441ba3eff88160c36af5b391",
    ("operonai-statistics", "1.5.1", "statistics.g_test"):
        "061469505c65265f4fd72222b0a8d8c97bb5fca509db5bca2c1b678dc1e01555",
    ("operonai-statistics", "1.5.1", "statistics.holm_adjust"):
        "5f83a4013bae6b2dc514c0e19dbc41f9ee82c879bf719bae7bab6f21c796a97c",
    ("operonai-statistics", "1.5.1", "statistics.jarque_bera"):
        "fa7a58916aa9df8a35e0f7dd0e53dc408d199257465513e7a598df48c2ef06ae",
    ("operonai-statistics", "1.5.1", "statistics.kruskal"):
        "147c445e07271948c087541fea0599453d8a1d4b0641c0ceaafedaa5f3b78931",
    ("operonai-statistics", "1.5.1", "statistics.levene"):
        "e5f9fdc6aff8e25edd938b810c40233bd1b4c26179b0c55effb100273131dc32",
    ("operonai-statistics", "1.5.1", "statistics.mann_whitney"):
        "f6e99556a3ed670b9204ce6e0bdd3929fa8ed96a4e82f438fc140ee65b82acab",
    ("operonai-statistics", "1.5.1", "statistics.mcnemar"):
        "ee539699b46ab1a18e39ca413c9620e00cc5e498a55edc13a143e2f6c31b3c03",
    ("operonai-statistics", "1.5.1", "statistics.normaltest"):
        "56e535598b9a6fce57d1f3e4f122589b08617ee9aecc7db2363f21bfc295e9a1",
    ("operonai-statistics", "1.5.1", "statistics.sign_test"):
        "2e105a354ba4b59c43ab428fa692cf8484a258abc9d9f1351d1609137aef286f",
    ("operonai-statistics", "1.5.1", "statistics.ttest_independent"):
        "b6a60593f5af5d2f6f951fe4bd829abf61a57cf36a7362fb827ce0feff653834",
    ("operonai-statistics", "1.5.1", "statistics.ttest_one_sample"):
        "cc40bce0239882d0d681a152f0f8292de366fceab28a5b5dbf47c55d91013d43",
    ("operonai-statistics", "1.5.1", "statistics.ttest_paired"):
        "88aa7c056624800f6c65cce353458c4f4af5583cdf58ad37818cb1f4a458ca73",
    ("operonai-statistics", "1.5.1", "statistics.var_test"):
        "56d3a313539da82ea887ccd114783a0fcbb4e97452e111d6be4ecec1f1057a6c",
    ("operonai-statistics", "1.5.1", "statistics.welch_anova"):
        "bef6b73677ae511a38f596fc18143e61003d7d687b70c3e38acfe38aa446d8d1",
    ("operonai-twosample", "1.0.1", "twosample.ansari_bradley"):
        "3103aac93f7a7442dbff72685a8a8617f1454d144e15c9cce0dc1b816204477f",
    ("operonai-twosample", "1.0.1", "twosample.mood_median_test"):
        "9ba778632e4d5b9385309f515e05f68a8266e353e0bee87eecea106e7eb18153",
    ("operonai-twosample", "1.0.1", "twosample.mood_scale"):
        "6cf0f89f1c408b3d620282e98a6b9f25933816e421d03d0f3168372164897b71",
    ("operonai-twosample", "1.0.1", "twosample.yuen_test"):
        "58cf524b74aee5ad632ec2d10e6a22d52c6989501f2f62d3a8f1675da1e7c006",
    # OperonSI identities preserve the reviewed source and comparison cases (docs/protocol/operator.md).
    ("operonsi-agreement", "1.0.0", "agreement.bhapkar_test"):
        "40ca8c9db88937c9e39b4285bfd18a5fb3888f362bf6b9cbd04ff0105a080fac",
    ("operonsi-agreement", "1.0.0", "agreement.cochran_q"):
        "be1cda6e5108fd359826b9b0faad0cff4878dc19fa7f0d1cfa521eb45530bc70",
    ("operonsi-agreement", "1.0.0", "agreement.cohens_kappa"):
        "422d0fd3baf135dc8ef190b2fcb35ae4c6b1a51d55d816885042bcfdcde5aa54",
    ("operonsi-agreement", "1.0.0", "agreement.fleiss_kappa"):
        "08c7c21fbac0776c3c7592e6167169770e3ef7b47d7dfe7dd41664ad338f9fa4",
    ("operonsi-agreement", "1.0.0", "agreement.stuart_maxwell_test"):
        "09c5dd219fe2c2f96a4c0e5f6128c6781da951d60646e9093558df22e623a56f",
    ("operonsi-alignment", "1.0.0", "alignment.join"):
        "e1ce33fa4d6757bcb084332b44188293e76b4ff966610fb5a31cedaf69f1ff53",
    ("operonsi-annotation", "1.0.0", "annotation.expand"):
        "da2c382c8560200b3be877dee485425ca50959eb4aedcbffa242bb22077f3379",
    ("operonsi-association", "1.0.1", "association.cramer_v"):
        "19473f711f533d98d775f1b9b47a9befe303278729c467f32fe063701b723512",
    ("operonsi-association", "1.0.1", "association.kendall_tau_b"):
        "5b7a3d4854341c9eefd0d2ef078ecbd08ee6170b64d3f90575b7f9a7801a9d9a",
    ("operonsi-association", "1.0.1", "association.pearson_contingency"):
        "db4bed7739fc489e1faa364de03ff7e502d58f2c9a3f05b6f5027d694716aaf1",
    ("operonsi-association", "1.0.1", "association.somers_d"):
        "415687ce0d05f242b4760de3c0edcb318be992d5d40dea0dc8805f0cd770a9a1",
    ("operonsi-association", "1.0.1", "association.tschuprow_t"):
        "d8bdb2ef26c839c6c3619efb1a68a6cf1e5d18141a941ec4ad359dd59f4d2a03",
    ("operonsi-binomial", "1.0.0", "binomial.interval"):
        "9eab137276ab1726ddca39a0ffd66818629de0e0bb9dba37fec5ff342ab7ea40",
    ("operonsi-bivariate", "1.0.0", "bivariate.kendall"):
        "216e872463cb17076bb929dd3ad9748825afc3181f7349952005516e53006041",
    ("operonsi-bivariate", "1.0.0", "bivariate.ols"):
        "c6f4d1e3227245f99dc056ecb43bdcad341330864eb92062ff85d66f317267d5",
    ("operonsi-bivariate", "1.0.0", "bivariate.pearson_r"):
        "ac08eec776b0384c1bcdba39c3829917864cbdaad75b334b970bae0cb3f1860e",
    ("operonsi-bivariate", "1.0.0", "bivariate.siegel"):
        "032b9ccbf186c194b5d0fc4ecaf7950d72aa024480bb90802de00f33a78e0c82",
    ("operonsi-bivariate", "1.0.0", "bivariate.spearman_rho"):
        "5c49c66bba53907afc7f3239b220d39e21d95874bafe477451286dabb9ac88db",
    ("operonsi-bivariate", "1.0.0", "bivariate.theil_sen"):
        "95e9c0f51f417c6a304dc25db02656297b8e2c867f8f4376c4cf8e3a509b83ee",
    ("operonsi-calibration", "1.0.0", "calibration.calibration_curve"):
        "a93a5e050f4c6295afb672f9a33e9776abdd22e483edcb891eb66e0b09d199df",
    ("operonsi-calibration", "1.0.0", "calibration.calibration_slope"):
        "b87003cb64ff455d44fd43c4b59c1b01314283789eee8ca97e4dbc185196c5e2",
    ("operonsi-calibration", "1.0.0", "calibration.hosmer_lemeshow"):
        "c37cc15b36369e0a8e65705f58a7d564a160c5f381f0c8e58f3208524115be65",
    ("operonsi-classification", "1.0.2", "classification.classification_metrics"):
        "7e3f385535e8acce4bc94733fcb86c0c560ecd00db9901fb7fdcb5e4e21d2c23",
    ("operonsi-classification", "1.0.2", "classification.decision_curve"):
        "ce9e189499a2d82c964a407007125a9fc87b53ffe19201d1c32f80734e3632dc",
    ("operonsi-classification", "1.0.2", "classification.delong_auc"):
        "7d869ccb3e1fc7a1203e8abe3b89476d13d4b2a12618ed9c665ccea0d58ef6b6",
    ("operonsi-classification", "1.0.2", "classification.precision_recall_curve"):
        "f9b655be1af0fb8981fb9d038aa5164355718132c27e81694b0a3f8e13d85310",
    ("operonsi-classification", "1.0.2", "classification.roc_comparison"):
        "0ee03965d7bbe39613d5e385274db0b4ea8d884ab2ae30def0375d45f4cc1e66",
    ("operonsi-classification", "1.0.2", "classification.roc_curve"):
        "203c87d02fee484e8da51e75aa1c767d9dab386b4cd4c56dd2c3ea7fe0610c29",
    ("operonsi-classification", "1.0.2", "classification.youden_index"):
        "aa00064cff681f2b2fb65671929fca931fe01513408cbb9aea23dc6d5b2a90c1",
    ("operonsi-diagnostics", "1.0.0", "diagnostics.breusch_godfrey"):
        "53cf9aa16577dad71feebc872e9f719621c4976bc110820e24320ca50453073d",
    ("operonsi-diagnostics", "1.0.0", "diagnostics.breusch_pagan"):
        "df0826e33311d87c73ea00eeb0e851a38d1efa1b08e761390fe86759cd46776e",
    ("operonsi-diagnostics", "1.0.0", "diagnostics.reset_test"):
        "6ad8e5583c496e1855b074bf6c21a35a7917b4e2fa73914f88e4c245679768d9",
    ("operonsi-diagnostics", "1.0.0", "diagnostics.white_test"):
        "2bd9788feaf9ecb2acaf5185841840b78d411a4e8bfc9a7cf49c961008a56ed0",
    ("operonsi-forecast", "1.0.0", "forecast.binary_set"):
        "bea48d4e6227eaf9de50554344ba70f57d2ac4f07802a9e6b2bd43c39841ca08",
    ("operonsi-forecast", "1.0.0", "forecast.changepoints"):
        "69f548074aa6aef87718ca154874e9db952cb916e62eeec1c32b5fe45bb47ad4",
    ("operonsi-forecast", "1.0.0", "forecast.interval"):
        "8fcd465bfd8872ca30f9cfe6564ef3e41a3a6efe9f09d1e327758c78a6205c8a",
    ("operonsi-forecast", "1.0.0", "forecast.local_level"):
        "b0800590ee3937af61662049ecb8aed688c4ec369ab56f3e1bcbf8ccca9a8b8a",
    ("operonsi-forecast", "1.0.0", "forecast.viterbi"):
        "abedaa81e65ff3db6afa1fb79a034e32dcbce27abcea4e95490b3876295a5a43",
    ("operonsi-glm", "1.0.0", "glm.gamma"):
        "4687911cea58c6dfc8315629d742749dfda8df30d6764aeba37c17641910172a",
    ("operonsi-glm", "1.0.0", "glm.inverse_gaussian"):
        "9a1d18d96323c5b893428f122c7f988a60d3de4f7b2e8ce400c2c8b2f6129ca6",
    ("operonsi-glm", "1.0.0", "glm.negative_binomial"):
        "3d62c56be5ef46ccd968c1d16cb33c6a014df756bb03ff79ad25da63aa045ac7",
    ("operonsi-glm", "1.0.0", "glm.poisson"):
        "2256797d982cc508ae2c1add3f730244046401fe3d23c5d0ef326a82d2ec6403",
    ("operonsi-grayscale", "1.0.0", "grayscale.otsu_mask"):
        "50c08d9da5b3bb8b81e4b1fcfeb709264e49f98154f07e133706ebe47e8ff460",
    ("operonsi-influence", "1.0.1", "influence.cooks_distance"):
        "578c074becbdc328c08233b88aa03a1720bb52da8b871709c9aa57edd88206e8",
    ("operonsi-influence", "1.0.1", "influence.covratio"):
        "bea13ddae985cd8f41d4e6d90824702905cc58ba86f4a24164bc32c822df5f89",
    ("operonsi-influence", "1.0.1", "influence.dfbetas"):
        "598af17762f1c62878ed37f36f5792079c3caae5287061aebcb695df6b2b75e8",
    ("operonsi-influence", "1.0.1", "influence.dffits"):
        "31ea7e5796f3282ba7e1d0a4eff3f2e19609bbb5840a3ba43e0232cbb3232b69",
    ("operonsi-influence", "1.0.1", "influence.leverage"):
        "9836f4816d0d13fb6b9c39d8e5d4f05c8065d892cd89401429a3657de882c967",
    ("operonsi-influence", "1.0.1", "influence.press"):
        "8760019a37b6b36d59cab529088e11b232e3c561e599a140fdf5203b823ff882",
    ("operonsi-influence", "1.0.1", "influence.standardized_residuals"):
        "80406105bc432b83d056da608ca8c7d6854be00e1f6ea3e9c6890294a5233729",
    ("operonsi-influence", "1.0.1", "influence.studentized_residuals"):
        "298f2118a931557f1441b87503250e6027e482e00aa0ba72e58c5ad4ff5de891",
    ("operonsi-matrix", "1.3.2", "matrix.cpm"):
        "338bda1e2e26bf76002f9b91717acc0c7af55499398b942dad6ee4f069986f82",
    ("operonsi-matrix", "1.3.2", "matrix.read_mtx"):
        "fd163cf3fa731a4e9802889ebf36f5839e845b58e6902062209101f51284a1cc",
    ("operonsi-matrix", "1.3.2", "matrix.score_difference"):
        "8381c4b71f2cd034966b90ba06dc19692faaa2b2a933f59b7775682ed87b42b7",
    ("operonsi-matrix", "1.3.2", "matrix.select"):
        "b01e97493a73e57dd72456ed01d040620ae80dd831d07f4873e8cf6b4308d82d",
    ("operonsi-matrix", "1.3.2", "matrix.to_mtx"):
        "9f5b6ce001eebe001587e51830eb37ceb709d95baa4e39f0b109ee471295209c",
    ("operonsi-matrix", "1.3.1", "matrix.cpm"):
        "3b4b852a46707360c84289a95733e409d5175ba5ce9222428a943dd850d5288e",
    ("operonsi-matrix", "1.3.1", "matrix.read_mtx"):
        "99674aea4fb555924a6f9358e869dea31eea07c8bb8ccff0b0ac62bc8f127bc5",
    ("operonsi-matrix", "1.3.1", "matrix.score_difference"):
        "38f9fef3d0579381d71b872f016dff690026e94eb40094279f366dadce71373d",
    ("operonsi-matrix", "1.3.1", "matrix.select"):
        "e15a20cb7a7756acceea4e391a4436a93064efda35218b31b9f092ac3218cc59",
    ("operonsi-matrix", "1.3.1", "matrix.to_mtx"):
        "5af233bcd8bf96cb4d6e15cb4514514750f21d154f20f845dcd4bcd587704998",
    ("operonsi-partial", "1.0.0", "partial.pearson"):
        "3baa196ededb2f2e34fef070e4e80511a7f5e698d77bee4fa0cc4f3b75cb592d",
    ("operonsi-partition", "1.1.1", "partition.adjusted_rand_index"):
        "fd152b0a9bf4e244f706277ffd149dd04b4b593f485f9d4c3ef6ab1eb982cc93",
    ("operonsi-partition", "1.1.1", "partition.fowlkes_mallows"):
        "9a9d7a91a4ade22868a49a0559fc7fd07c8318622afb98ba30e9eee044abc2e3",
    ("operonsi-partition", "1.1.1", "partition.homogeneity_completeness_v_measure"):
        "9edfee5ca775850b4bb5bbebe9074b3dc7b219e389df6bc86fa5dacd19dfe58e",
    ("operonsi-partition", "1.1.1", "partition.mutual_info_score"):
        "af461b362f80a79be1085d66c6782c0132a1924c5b056e9b383afcd410c62dbb",
    ("operonsi-partition", "1.1.1", "partition.normalized_mutual_info"):
        "a96e22ab884877af0af2e9322a785cf031abe167a27ef6c24f70bc49cc70ec0a",
    ("operonsi-partition", "1.1.1", "partition.pair_confusion_matrix"):
        "4b3fd653cbecfd37a120467f0e86ce8b2a1b43b68d92adfb214a52049b3db17e",
    ("operonsi-partition", "1.1.1", "partition.rand_index"):
        "a81fdb1301dcfacd2cbae3de9fbfb08b6202ef6d1c62f92091b2902f76155043",
    ("operonsi-partition", "1.1.1", "partition.variation_of_information"):
        "9a14e5728ce82011efd723f1d7697da466b2780dda514237830ef0a793a8afe5",
    ("operonsi-posthoc", "1.0.0", "posthoc.conover"):
        "92a8d7d8a0451820f3bd1367451718a31e0e5ff2d29e0998af6469e781c9bf68",
    ("operonsi-posthoc", "1.0.0", "posthoc.dunn"):
        "0e3c086e21618eb7019e2094d96238997997653342358bb52525feb86acd8dbf",
    ("operonsi-probability", "1.0.0", "probability.correction"):
        "7d2e7da8b47877f52d92c9fb79e631381bf2c630d6392a29bc1f083eab2c3949",
    ("operonsi-probability", "1.0.0", "probability.fisher_combined"):
        "a913d303bbd5a302af51c0cf88f8617b245987258a92039df1d3a642edf380be",
    ("operonsi-probability", "1.0.0", "probability.storey_qvalue"):
        "8264580f8e608d591ef0a2a0c2dd6a2d6fe88dfcf40543334ba138536b248afb",
    ("operonsi-seed", "2.7.1", "operonsi-seed.describe"):
        "b03abe0e8855cd89498d5fb1899c8370471ede9d6cb08ec7f53ea5474ec9f267",
    ("operonsi-seed", "2.7.1", "operonsi-seed.impute"):
        "e50685f368367b2aed796bef2c5d06d152e50a5582181bd6df3ec07cfec622d2",
    ("operonsi-seed", "2.7.1", "operonsi-seed.log_transform"):
        "c939cc4a89b53e6d1175096abb7ccca9adb41958768c59a20fbb2cc1f446688a",
    ("operonsi-seed", "2.7.1", "operonsi-seed.min_max_scale"):
        "74017fa6624ed6aa2b4d80f5b88c6c0ba83c46595b46141cfef73f9a442642b4",
    ("operonsi-seed", "2.7.1", "operonsi-seed.missing"):
        "2261a3bf422d73e23ff8767826e5d24ce0827a44fe40df74fda5b448be28fa86",
    ("operonsi-seed", "2.7.1", "operonsi-seed.rank_transform"):
        "2570adc276f668be87266a1b60bddeac4c91844da8fe4382b8a557263e01251d",
    ("operonsi-seed", "2.7.1", "operonsi-seed.read_table"):
        "5b710d39450c942b44f24fa312c475e4d790b89480bad63d3932e6998724eb07",
    ("operonsi-seed", "2.7.1", "operonsi-seed.robust_scale"):
        "3beb453ad887a32bb180314cc69ddeec0beffb6930c7ab2482dd910d91fea9e6",
    ("operonsi-seed", "2.7.1", "operonsi-seed.scale_features"):
        "184a3c8ac98c110d1c4283bdeba1df90f4a0825ab2ecc0bc8d44765a452043aa",
    ("operonsi-seed", "2.7.1", "operonsi-seed.softmax"):
        "5e5a667649f83d2fab1770f85b8e4a5aa696fde76db7e7277a241a61453c5c65",
    ("operonsi-seed", "2.7.1", "operonsi-seed.to_csv"):
        "1cd2acbe42020dc2306aea7656b3218ed60072a2ab1bd1212b97e41110e9b7bd",
    ("operonsi-seed", "2.7.1", "operonsi-seed.transpose"):
        "5561fa9ef4258e485be2d5f60acf34387a5cbe01685d5c267c7b1368d584f920",
    ("operonsi-seed", "2.7.1", "operonsi-seed.winsorize"):
        "945d93ca7afe970d0abe8117c431ef62f7ed042d236133ded9fd0b8bb8d1f1e3",
    ("operonsi-seed", "2.7.1", "operonsi-seed.zscore"):
        "897a92ba3486b8c770734fb340c45128f8a02b03c91937e5b4d13947e8873155",
    ("operonsi-similarity", "1.0.0", "similarity.sample_matrix"):
        "05babacc856b37baf894208f394265de24fa577545ebb9aa697a6d89ec061f1a",
    ("operonsi-spatial", "1.4.1", "spatial.agreement"):
        "ea30b4139f1b85a3b65fdae6000814ea8fc1baf6139bb52fd531d8035d4210e7",
    ("operonsi-spatial", "1.4.1", "spatial.neighbors"):
        "89b57608d9afd9445d4f269c17949bdae54bb133efb877b4e5b405d560ffafcb",
    ("operonsi-spatial", "1.4.1", "spatial.normalize"):
        "c1cb381077688b4804836b9f5707d1a0924f8602b69542e3ab7ca83b92e16a57",
    ("operonsi-spatial", "1.4.1", "spatial.partition"):
        "08954f5d65e3511a933d6b29ea5912b0c77da0d468da91c7f2024f6e0f04b110",
    ("operonsi-spatial", "1.4.1", "spatial.read_reference"):
        "ed2e9ebf91603b8c03811afbe46db6bbabb00a129c849dc516587f2b04d5c63c",
    ("operonsi-spatial", "1.4.1", "spatial.smooth"):
        "746c33385ab832be771c951d2c67dd31c9f0b5e1a9e895d0ecfab7d35e3ce9d5",
    ("operonsi-statistics", "1.5.1", "statistics.agostino_test"):
        "9245a047950fcce999275be4b2d708b35c137a7dafe896b764f05a39d14d3fc6",
    ("operonsi-statistics", "1.5.1", "statistics.anova"):
        "a7b7635c112169de9684d46e1cb8baff29c68fbb961becd6c4894de4a3bbb2f3",
    ("operonsi-statistics", "1.5.1", "statistics.anscombe_test"):
        "f69e3c9e3b0a1f1856ef20e6caa94beac07c6fe6c3878e4877d7b0539ef166de",
    ("operonsi-statistics", "1.5.1", "statistics.bartlett"):
        "674698db535f9224b96b8f0b5aa8e33ef5939a8f589b9f609dc7bc8eb56478b4",
    ("operonsi-statistics", "1.5.1", "statistics.bh_adjust"):
        "41f8feb8349f00918fe6ec9608e1c9292001708a4ea8270be7a123ee8678671e",
    ("operonsi-statistics", "1.5.1", "statistics.bonferroni"):
        "af612d185a8eb92ab9f90f9d1b2c9b0ed8fbfe68918f85492fa1ab364bde983e",
    ("operonsi-statistics", "1.5.1", "statistics.by_adjust"):
        "139c3bdec0f3107a3b918e69e189522b786fb2a1b859a04861e96635e4b056e8",
    ("operonsi-statistics", "1.5.1", "statistics.chi_square"):
        "a43e5c230e1967717a8597a70072e3ba35816fa434644b180831a0c632442c02",
    ("operonsi-statistics", "1.5.1", "statistics.fisher_exact"):
        "62134e2199f851a8a995b570363ab9fbe836988767f92ce2b8addfd6de849d15",
    ("operonsi-statistics", "1.5.1", "statistics.friedman"):
        "24f279feb5833db14f549789943b873025bcfbfe8a21b09a6172827495d31189",
    ("operonsi-statistics", "1.5.1", "statistics.g_test"):
        "b7ba87723c2c4169a87e1c077dd8bfecaa5700f6ebf42eafff61bc2d0379cfd2",
    ("operonsi-statistics", "1.5.1", "statistics.holm_adjust"):
        "5713c38397f6492db74f80abbed14437282b0247cf3c73a147d2824ce262cb9e",
    ("operonsi-statistics", "1.5.1", "statistics.jarque_bera"):
        "b0f43ce1f0f7f08309818c9fe9d8973cf49ec3bd4a899fd5d38af63707041d8a",
    ("operonsi-statistics", "1.5.1", "statistics.kruskal"):
        "98743bd7b66f6d86102939f6b98eb418ae05d61019b577b5de81a2effee997ec",
    ("operonsi-statistics", "1.5.1", "statistics.levene"):
        "1f6dcf4fb807f0e6535e63f6edc09e67bbfd459e6a84d9d5543ac0636895183a",
    ("operonsi-statistics", "1.5.1", "statistics.mann_whitney"):
        "555393f7d74a6883214220f60b52b75972457657f0291645fa0aba580027cce1",
    ("operonsi-statistics", "1.5.1", "statistics.mcnemar"):
        "a8253e7599450fdd2dfa95091ee782d5f494f103a2f70b5b14f4a313d82848c2",
    ("operonsi-statistics", "1.5.1", "statistics.normaltest"):
        "e7d5f1c8f69b98fe299626e59d663a46fe0c321c81bcb6ccef224e89310cb989",
    ("operonsi-statistics", "1.5.1", "statistics.sign_test"):
        "fd21fbffc2b1e7ef50d9046212debc3b17a0c692f1546c1140447f2874af8990",
    ("operonsi-statistics", "1.5.1", "statistics.ttest_independent"):
        "9e4fbd71d299ae728212f619c06a11b89edfae3ab047d0480a8ef8fa4da926a7",
    ("operonsi-statistics", "1.5.1", "statistics.ttest_one_sample"):
        "bbe66c139b80e20938496ecc4c52d6542d508a21b02fcadb32a49e647d810a9c",
    ("operonsi-statistics", "1.5.1", "statistics.ttest_paired"):
        "fe816bd163917d402da7f1a26b1feca081b3ede493a500bfb68949a7dcb5fc50",
    ("operonsi-statistics", "1.5.1", "statistics.var_test"):
        "7aac415c45bba383ecdf78be7f18874f2ba4803cee9fda5ee6f56d594fd595f0",
    ("operonsi-statistics", "1.5.1", "statistics.welch_anova"):
        "98034e7d9caf3674eae34f4506668ce7c7b5626ddba589fc4c18dc1b6d70f9aa",
    ("operonsi-twosample", "1.0.1", "twosample.ansari_bradley"):
        "37db679f4ff1c8d2afede47bd995c2bdfb98cc56e5ecc6104f5dc344d2756957",
    ("operonsi-twosample", "1.0.1", "twosample.mood_median_test"):
        "6fc2810e267463825e60aa3d8e0faeb5d9e9c7c681ffc45ef4043bcc777028d5",
    ("operonsi-twosample", "1.0.1", "twosample.mood_scale"):
        "4eedaa0c0315353148edc7ba213b9abd23e73e71ca425b032bde052630703990",
    ("operonsi-twosample", "1.0.1", "twosample.yuen_test"):
        "1f078b6f1e630c33216c3b4515450d010510f0947857e83ab62bf8f9fcca18f0",
}
RELEASES = {identity[:2] for identity in _REVIEWED}
REQUIRED = ("operator.json", "operator.md", "validation.json")
COMPANIONS = (*REQUIRED, "asset-plan.json")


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
        # Validate installed source hints for legacy releases without requiring or forwarding them.
        if "asset-plan.json" not in files:
            return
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
    if "capsule_id" in manifest:
        from ..libraries.adoption import validate_collection
        validate_collection(manifest, payload, library)
        return
    release = library["name"], library["version"]
    supplied = {path for path in payload if path.rsplit("/", 1)[-1] in COMPANIONS}
    # Earlier distributions could include standalone acquisition plans.
    if not creating and release not in RELEASES and supplied <= {"asset-plan.json"}:
        return
    entries = list(operator_entries(manifest, payload))
    modules = {entry for _, entry, _ in entries}
    required = {f"{directory(entry)}/{name}" for entry in modules for name in REQUIRED}
    allowed = required | {f"{directory(entry)}/asset-plan.json" for entry in modules}
    if (len(required) != len(entries) * len(REQUIRED) or not required <= supplied <= allowed
            or any(p.endswith("asset-plan.json") and p not in allowed for p in payload)):
        raise ValueError("Missing, shared or unexpected operator files")
    definitions = {}
    for metadata, entry, _ in entries:
        key = _identity(metadata)
        source = collect(entry, payload, assets=metadata["assets"], other_entries=modules)
        files = companions(payload, entry)
        check_files(key, (metadata, source), files, definitions=definitions)


def asset_sources(metadata, files):
    from ..assets.library_files import _project, _merge

    if "asset-plan.json" not in files:
        return {}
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
        "asset_requirements": _object(files["operator.json"])["assets"],
        "validation": _object(files["validation.json"]),
    }
