@echo off
pushd \\wsl.localhost\Ubuntu-24.04\home\gavin\Operon\frontend
node node_modules\vitest\vitest.mjs run %*
popd
