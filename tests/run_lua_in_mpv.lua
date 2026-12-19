-- 没有 Lua 解释器时，用 mpv 自带的 LuaJIT 跑 test_lua.lua：
--   mpv --no-config --idle=yes --vo=null --ao=null --script=tests/run_lua_in_mpv.lua
-- 要在源码根目录里运行。先让 mpv 的真模块让位，测试才会用假的。
for _, m in ipairs({ 'mp', 'mp.utils', 'mp.msg', 'mp.input' }) do package.loaded[m] = nil end
local ok, err = pcall(dofile, 'tests/test_lua.lua')
if CONF_PATH then os.remove(CONF_PATH) end
if not ok then print('FAILED: ' .. tostring(err)) end
io.stdout:flush()
os.exit(ok and 0 or 1)
