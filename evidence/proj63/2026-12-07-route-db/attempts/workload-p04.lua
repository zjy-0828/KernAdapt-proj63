-- Preserve the packaged OLTP transaction and count only successful returns.
dofile("/usr/share/sysbench/oltp_read_write.lua")
local execute = event
local finish = thread_done
local committed = 0

function event()
   execute()
   committed = committed + 1
end

function thread_done()
   finish()
   print(string.format("P63CLIENT id=%d commits=%d", sysbench.tid, committed))
end
