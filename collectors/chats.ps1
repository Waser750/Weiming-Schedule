#Requires -Version 7.2
# Only explicitly named Weixin windows or an active chat with a matching header.
param([switch]$Enabled,[int]$Session=-1,[string]$TargetFile)
$ErrorActionPreference='Stop'
if(!$Enabled -or !$IsWindows -or $Session -lt 1 -or (Get-Process -Id $PID).SessionId -ne $Session){
    throw '未授权或不在指定 Windows 会话中'
}
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$target=Get-Content -Encoding utf8 -Raw -LiteralPath $TargetFile | ConvertFrom-Json -AsHashtable
if(!$target.enabled -or !$target.chats.Count){throw '没有指定会话'}
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$AE=[System.Windows.Automation.AutomationElement]
$CT=[System.Windows.Automation.ControlType]
$Tree=[System.Windows.Automation.TreeScope]
function Get-VisibleChatLists([string]$name){
    $ids=@(Get-Process -Name Weixin -ErrorAction SilentlyContinue | Where-Object {$_.SessionId -eq $Session} | ForEach-Object {$_.Id})
    foreach($window in $AE::RootElement.FindAll($Tree::Children,[System.Windows.Automation.Condition]::TrueCondition)){
        if($window.Current.ProcessId -notin $ids -or $window.Current.IsOffscreen){continue}
        if($window.Current.ClassName -notmatch '^mmui::(MainWindow|ChatWindow|ChatIndependentWindow|ChatSingleWindow|SingleChatWindow)$'){continue}
        $independent=$window.Current.ClassName -ne 'mmui::MainWindow'
        if($independent -and $window.Current.Name -cne $name){continue}
        if(!$independent){
            $headers=@($window.FindAll($Tree::Descendants,[System.Windows.Automation.PropertyCondition]::new($AE::ControlTypeProperty,$CT::Text)) |
                Where-Object {!$_.Current.IsOffscreen -and $_.Current.Name -ceq $name -and
                    ($_.Current.AutomationId -match '^(chat_title|chat_name|ChatTitle)$' -or $_.Current.ClassName -match '^mmui::(ChatTitle|ChatHeaderTitle)')})
            if($headers.Count -ne 1){continue}
        }
        $lists=@($window.FindAll($Tree::Descendants,[System.Windows.Automation.PropertyCondition]::new($AE::ControlTypeProperty,$CT::List)) |
            Where-Object {!$_.Current.IsOffscreen -and $_.Current.Name -cin @('消息','消息列表','Messages')})
        if($lists.Count -eq 1){$lists[0]}
    }
}
$result=@()
foreach($name in $target.chats){
    $items=@()
    try{
        $lists=@(Get-VisibleChatLists $name)
        if($lists.Count -ne 1){throw '未唯一匹配'}
        $key=$lists[0].GetRuntimeId() -join '.'
        $items=@($lists[0].FindAll($Tree::Children,[System.Windows.Automation.PropertyCondition]::new($AE::ControlTypeProperty,$CT::ListItem)) |
            ForEach-Object {if($_.Current.Name.Trim()){$_.Current.Name}})
        $after=@(Get-VisibleChatLists $name)
        if($after.Count -ne 1 -or ($after[0].GetRuntimeId() -join '.') -ne $key -or !$items.Count){throw '会话变化或不可读'}
        $result+=@{name=$name;items=$items;status='loaded'}
    }catch{
        $result+=@{name=$name;items=@();status='unavailable'}
    }
}
[Console]::WriteLine((ConvertTo-Json -Depth 4 -InputObject $result -Compress))
