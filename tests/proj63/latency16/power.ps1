# Read only power source transitions. Do not change the system power policy.
param([datetime]$StartMark = [datetime]'2026-12-16T00:00:00')
$limit = Get-Date
$filter = @{
    LogName = 'System'
    ProviderName = 'Microsoft-Windows-Kernel-Power'
    Id = 105
    StartTime = $StartMark
    EndTime = $limit
}
$events = @(
    Get-WinEvent -FilterHashtable $filter -ErrorAction Stop |
        Sort-Object TimeCreated |
        ForEach-Object {
            $evt = $_
            $xml = [xml]$evt.ToXml()
            $on = @($xml.Event.EventData.Data |
                Where-Object { $_.Name -eq 'AcOnline' } |
                ForEach-Object { $_.'#text' })
            if ($on.Count -ne 1) { throw 'Missing or duplicated AcOnline' }
            [ordered]@{
                local = $evt.TimeCreated.ToString('o')
                id = $evt.Id
                ac_online = [System.Convert]::ToBoolean($on[0])
            }
        }
)
[ordered]@{
    log = $filter.LogName
    provider = $filter.ProviderName
    start = $StartMark.ToString('o')
    through = $limit.ToString('o')
    events = $events
} | ConvertTo-Json -Depth 5
