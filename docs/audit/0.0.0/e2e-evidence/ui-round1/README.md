# Recorded UI trial walkthrough (round 1)

- started_at: 2026-12-12T19:32:57.075791+00:00
- finished_at: 2026-12-12T19:34:30.993030+00:00
- downloads origin: http://127.0.0.1:8765/downloads
- installed Studio: http://127.0.0.1:8766
- Windows install root: C:\OperonTrial\root-40
- Linux install root (SSH): /home/gavin/operon-40 (ssh -p 2222 gavin@localhost)
- recording: 87 frames, 93.009s, gif sha256 fb5b94b839b5b645011294b199e76ec2b33324a15cd7890d7e5a2a7c37b134ff

## Steps

- `demo-console-started`: 
- `installed-studio-ready`: studio=http://127.0.0.1:8766
- `evidence-download`: name=operon-0.0.0-40-linux-x86_64.tar.gz, sha256=ffbababc28f991199492bfdd83a991eb7fdfa046be3ae46eb3cedfba7591f787
- `evidence-download`: name=operon-0.0.0-40-windows-x86_64.zip, sha256=f61df9762709e38408deadeca4628a8b725221f823742ff2146da1cb0208677e
- `demo-console-steps`: steps=['03:31:14  1/6 list trial downloads', '03:32:59  1/6 list trial downloads', '03:33:03  2/6 download Windows and Linux packages from the trial page', '03:33:09  3/6 clean Windows root install', '03:33:19  4b/6 create the first owner account (recorded bootstrap)', '03:33:22  4/6 SSH to the Linux server and install the Linux package', '03:34:08  5/6 start the installed Studio (Windows)']
- `downloads-page`: files=['operon-0.0.0-40-linux-x86_64.tar.gz', 'operon-0.0.0-40-windows-x86_64.zip']
- `ui-login`: account=admin
- `ui-page`: route=#/modules
- `ui-page`: route=#/slots
- `ui-page`: route=#/accounts
- `ui-page`: route=#/tokens
- `ui-page`: route=#/root
- `ui-page`: route=#/graphs
- `ui-page`: route=#/capsules
- `ui-page`: route=#/receipts
- `ui-command`: command=version.version, output={
  "schema": "execute/1",
  "ok": true,
  "exit_code": 0,
  "receipt_id": null,
  "result": {
    "build": 40,
    "data_schema": "data/1",
    "product": "0.0.0",
    "protocols": {
      "asset-plan": 1,
      "asset-requirements": 1,
      "asset-store": 1,
      "builtin": 1,
      "capsule": 1,
      "data": 1,
      "env-lock": 1,
      "envelope": 1,
      "graph": 1,
      "mcp-token": 1,
- `recording`: frames=87, duration_seconds=93.009, gif_sha256=fb5b94b839b5b645011294b199e76ec2b33324a15cd7890d7e5a2a7c37b134ff

## Captures

- 01-downloads-repo.png sha256 8ecded5df3ee08ed39aa2d94d7db0a248f4b4646e650cfce388f790f45fcecd7
- 02-studio-login.png sha256 3a74e17ff23af4a0e3ddda2463dbb36bd5d521d04fd9998023212615d195a30f
- 03-bootstrap-filled.png sha256 d8d71abe40d0d8a5042858da292fd6dd803c94fa2bee292a4630f12a0b3d3b2e
- 04-overview.png sha256 da39914926d5b783e474864d8e2a1239ff7a323fce0faeff6661c9b7d0e238ae
- 05-modules.png sha256 b805cd166515c26b044fc869be6d916524b3d20f339d6374bfaec0293af53f0a
- 06-slots.png sha256 9c034eec3489d01c872a4d1d85cf551f9741839f4caa227f878701413b219f10
- 07-accounts.png sha256 092b9c14bf51b09d9cb450cfa724fb40cbf98c49f500fa22376436cef2623591
- 08-tokens.png sha256 755aa0eff5200ac9e0295e5bbad103840254b115e0bf0d0624004aff164df7a8
- 09-root.png sha256 9382d81447b2cc1dbb66e4420fa3733a7dbdee480a278583e56822efef24bce0
- 10-graphs.png sha256 161948674108f1225123f710e9689400d3a0ac4812e8b35230d049a5fb3ce0fc
- 11-capsules.png sha256 701bee9b5d790482dca13688269a6d56de20289680b1cb80e2d47569b150ee4f
- 12-receipts.png sha256 0ab735d1521ba4694ba741fa9aff6f826d9dd6c40b7f82f8534cbcb22e915d14
- 13-command-form.png sha256 37a7a3ef1186b2544040fd9c094ab3857721b05b365f20a1b7351cd9b097ec12
- 14-command-result.png sha256 48c707655017d10996ef7279ad68300f33caec94d2ecf30b9bc2abd3e26ba864
- 15-receipts-after-command.png sha256 aff305bb3dd1753e495195e7267b45df74ec7950ce0daba33f5f6f402115ab18
