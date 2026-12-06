-- Preserve the packaged OLTP transaction and count only successful returns.
dofile("/usr/share/sysbench/oltp_read_write.lua")
local execute = event
local finish = thread_done
local committed = 0
local previous_retry = sysbench.hooks.before_restart_event
local retries = {}

function sysbench.hooks.before_restart_event(errdesc)
   local errno = errdesc.sql_errno
   retries[errno] = (retries[errno] or 0) + 1
   previous_retry(errdesc)
end

function event()
   execute()
   committed = committed + 1
end

function thread_done()
   finish()
   for errno, count in pairs(retries) do
      print(string.format("P63RETRY id=%d errno=%d count=%d", sysbench.tid, errno, count))
   end
   print(string.format("P63CLIENT id=%d commits=%d", sysbench.tid, committed))
end
