"""Scientific evidence carried by each operator under docs/protocol/operator.md."""

from __future__ import annotations

from fractions import Fraction
from hashlib import sha256
import json
import math

from ..graphs.bindings import _check_params, _identity, operator_ref
from ..libraries.manifest import _unique_fields
from . import documentation
from .sources import SourceTree


# Bind the reviewed evidence as well as the implementation. A recalculated
# manifest alone cannot distinguish a rewritten comparison from an original.
_REVIEWED = {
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
    """Check the delivered files without importing an operator or its reference."""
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
