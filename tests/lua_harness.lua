-- Fake mpv environment for running main.lua outside mpv (texlua / Lua 5.3)
local calls = {commands={}, bindings={}, msgs={}, async={}, overlays={}, props={},
               events={}, opts={}, timeouts={}, hooks={}}
local timers = {}
local clock = 0
local function json_encode(v)
  if type(v) == 'table' then
    local parts = {}
    for k, x in pairs(v) do parts[#parts+1] = string.format('%q:%s', tostring(k), json_encode(x)) end
    table.sort(parts); return '{' .. table.concat(parts, ',') .. '}'
  elseif type(v) == 'string' then return string.format('%q', v)
  else return tostring(v) end
end
local function json_decode(s)
  -- tiny decoder, good enough for the flat payloads used in the tests
  local src = s:gsub('"([%w_]+)":', '%1='):gsub('%[', '{'):gsub('%]', '}')
  local f = load('return ' .. src)
  return f and f() or nil
end
package.preload['mp'] = function()
  local mp = {}
  function mp.get_script_name() return 'yiqikan' end
  function mp.get_script_directory() return '/scripts/yiqikan' end
  function mp.find_config_file(p) return CONF_PATH end
  function mp.get_opt(k) return calls.opts[k] end
  function mp.get_property_native(k) return calls.props[k] end
  function mp.get_property(k, d) local v = calls.props[k]; if v == nil then return d end; return v end
  function mp.set_property(k, v) calls.props[k] = v end
  function mp.get_time() return clock end
  function mp.get_osd_size() return 1920, 1080, 16/9 end
  function mp.get_property_number(k, d) local v = calls.props[k]; if v == nil then return d end; return v end
  function mp.commandv(...) calls.commands[#calls.commands+1] = {...} end
  function mp.add_key_binding(key, name, fn) 
    calls.bindings[name] = {key=key, fn=fn}
    calls.msgs[name] = fn           -- mpv does this as well
  end
  function mp.register_script_message(name, fn) calls.msgs[name] = fn end
  function mp.register_event(name, fn) calls.events[name] = fn end
  function mp.add_hook(name, priority, fn) calls.hooks[name] = fn end
  function mp.add_periodic_timer(t, fn) timers[#timers+1] = fn; return {kill=function() end, resume=function() end} end
  function mp.add_timeout(t, fn)
    local entry = {delay=t, fire=fn}
    function entry:kill() self.fire = nil end
    calls.timeouts[#calls.timeouts+1] = entry
    return entry
  end
  function mp.command_native_async(t, cb) calls.async[#calls.async+1] = {t=t, cb=cb} end
  function mp.create_osd_overlay(fmt)
    local ov = {data='', visible=false}
    function ov:update() self.visible = true end
    function ov:remove() self.visible = false end
    calls.overlays[#calls.overlays+1] = ov
    return ov
  end
  return mp
end
package.preload['mp.utils'] = function()
  return {
    format_json = json_encode, parse_json = json_decode,
    getpid = function() return 4242 end,
    join_path = function(a, b) return a .. '/' .. b end,
  }
end
package.preload['mp.msg'] = function()
  local m = {}
  for _, n in ipairs({'info','warn','error','debug','verbose'}) do m[n] = function(...) end end
  return m
end
package.preload['mp.input'] = function()
  return { get = function(t) calls.input = t end, terminate = function() calls.input_closed = true end }
end
return {calls=calls, timers=timers, set_clock=function(t) clock = t end}
