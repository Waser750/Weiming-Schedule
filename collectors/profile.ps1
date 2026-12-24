#Requires -Version 7.2
# Optional Windows UI Automation. Reads one configured profile in the current signed-in session.
param([switch]$Enabled, [int]$Session=-1, [ValidateRange(15,3600)][int]$IdleSeconds=60,
      [ValidateRange(1,40)][int]$Limit=12, [switch]$History, [string]$TargetFile)
$ErrorActionPreference='Stop'
if(!$Enabled -or !$IsWindows -or $Session -lt 1 -or (Get-Process -Id $PID).SessionId -ne $Session){
    throw '未授权或不在指定 Windows 会话中'
}
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$target=Get-Content -Raw -Encoding utf8 -LiteralPath $TargetFile | ConvertFrom-Json -AsHashtable
$Account=$target.name
if(!$target.enabled -or !$Account -or $Account.Length -gt 100){throw '未指定已授权的公众号'}
$OutputPath=Join-Path (Split-Path -Parent $TargetFile) 'profile.json'
$RefreshProfile=$true
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
Add-Type -TypeDefinition 'using System;using System.Runtime.InteropServices;public static class WxFocus { [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow(); [DllImport("user32.dll")] public static extern bool ShowWindowAsync(IntPtr w,int show); }'
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class WxIdle {
    [DllImport("shell32.dll")] public static extern int SHQueryUserNotificationState(out int state);
    delegate bool Visitor(IntPtr window,IntPtr arg);
    [DllImport("user32.dll")] static extern bool EnumWindows(Visitor callback,IntPtr arg);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr hwnd,out int id);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern int GetClassName(IntPtr hwnd,System.Text.StringBuilder buf,int n);
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hwnd);
    [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr hwnd);
    public static IntPtr[] MainWindows(int[] ids) {
        var list=new System.Collections.Generic.List<IntPtr>();
        EnumWindows(delegate(IntPtr hwnd,IntPtr arg){
            int id;GetWindowThreadProcessId(hwnd,out id);
            if(Array.IndexOf(ids,id)<0)return true;
            list.Add(hwnd);
            return true;
        },IntPtr.Zero);
        return list.ToArray();
    }
    [StructLayout(LayoutKind.Sequential)] struct Pt {public int x,y;}
    [DllImport("user32.dll")] static extern bool ScreenToClient(IntPtr w,ref Pt p);
    [DllImport("user32.dll")] static extern bool PostMessage(IntPtr w,uint id,IntPtr flags,IntPtr lp);
    [DllImport("user32.dll")] static extern IntPtr WindowFromPoint(Pt point);
    [DllImport("user32.dll")] static extern bool GetCursorPos(out Pt point);
    public static long Position(){Pt pt;if(!GetCursorPos(out pt))throw new Exception("desktop unavailable");return ((long)pt.x<<32)|(uint)pt.y;}
    [DllImport("user32.dll")] static extern IntPtr GetAncestor(IntPtr w,uint flags);
    [DllImport("user32.dll")] public static extern IntPtr SetThreadDpiAwarenessContext(IntPtr c);
    public static IntPtr RootAt(int x,int y){return GetAncestor(WindowFromPoint(new Pt{x=x,y=y}),2);}
    public static bool SelectResult(IntPtr w,int x,int y) {
        Pt p=new Pt{x=x,y=y};
        if(GetAncestor(WindowFromPoint(p),2)!=w || !ScreenToClient(w,ref p) || p.x<=0 || p.y<=0)return false;
        var lp=(IntPtr)(p.x | (p.y<<16));
        return PostMessage(w,0x201,(IntPtr)1,lp)&&PostMessage(w,0x202,IntPtr.Zero,lp);
    }
    [StructLayout(LayoutKind.Sequential)] struct Last { public uint size; public uint tick; }
    [DllImport("user32.dll")] static extern bool GetLastInputInfo(ref Last last);
    public static uint LastTick() {
        var last=new Last {size=8};
        if(!GetLastInputInfo(ref last))throw new Exception("idle unavailable");
        return last.tick;
    }
    public static uint Millis() {
        var last=new Last {size=8};
        return GetLastInputInfo(ref last)?unchecked((uint)Environment.TickCount-last.tick):0;
    }
}
'@
$AE=[System.Windows.Automation.AutomationElement]
[void][WxIdle]::SetThreadDpiAwarenessContext([IntPtr](-4))
$CT=[System.Windows.Automation.ControlType]
$Tree=[System.Windows.Automation.TreeScope]
function Get-OfficialWindows {
    $session=(Get-Process -Id $PID).SessionId
    $ids=@(Get-Process -Name Weixin,WeChatAppEx -ErrorAction SilentlyContinue | Where-Object {$_.SessionId -eq $session} | ForEach-Object {$_.Id})
    foreach($win in $AE::RootElement.FindAll($Tree::Children,[System.Windows.Automation.Condition]::TrueCondition)){
        if($win.Current.ProcessId -in $ids){$win}
    }
}
function Find-OfficialElements($element,$kind) {
    $condition=[System.Windows.Automation.PropertyCondition]::new($AE::ControlTypeProperty,$kind)
    $element.FindAll($Tree::Descendants,$condition)
}
function Get-OfficialValue($element){
    $element.GetCurrentPropertyValue([System.Windows.Automation.ValuePattern]::ValueProperty,$true) -as [string]
}
function Get-OfficialPatternNames($el){
    ($el.GetSupportedPatterns() | ForEach-Object {$_.ProgrammaticName.Replace('PatternIdentifiers.Pattern','')}) -join ','
}
function Invoke-OfficialButton($element){
    Invoke-TargetControl { $element.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke() }
}
function Invoke-TargetControl([scriptblock]$action){
    Check-Idle
    $tick=[Environment]::TickCount64
    & $action
    Start-Sleep -Milliseconds 250
    # Chromium can update the input timestamp on UIA Invoke even with a stationary pointer.
    # Only accept a single reset in the first 120 ms, never later input or pointer movement.
    $newTick=[WxIdle]::LastTick()
    $elapsed=[Environment]::TickCount64-$tick
    if($newTick -ne $lastTick -and [WxIdle]::Millis() -ge ($elapsed-120) -and [WxIdle]::Position() -eq $startPointer){
        $script:lastTick=$newTick
    }
    Check-Idle
}

$biz='profile'
$userName=$target.username
$expectedBiz=$target.biz
$walker=[System.Windows.Automation.TreeWalker]::ControlViewWalker
function Check-Idle {
    if([WxIdle]::LastTick() -ne $lastTick -or [WxIdle]::Position() -ne $startPointer){throw '用户正在操作，已暂停'}
}
function Get-Profile {
    foreach($win in Get-OfficialWindows){
        if($win.Current.ClassName -notin @('Chrome_WidgetWin_0','mmui::MainWindow')){continue}
        foreach($d in Find-OfficialElements $win $CT::Document){
            if($d.Current.Name -cne $Account){continue}
            $v=Get-OfficialValue $d
            if($v -notmatch '^weixin://resourceid/SubscriptionProfile/profile\.html\?'){continue}
            $actualUser=([Web.HttpUtility]::ParseQueryString(([Uri]$v).Query))['userName']
            if($actualUser -and (!$userName -or $actualUser -ceq $userName)){
                $script:userName=$actualUser
                $record.profileUser=$actualUser
                return @{win=$win;doc=$d}
            }
        }
    }
}
function Get-OfficialTabs($win){
    $tabs=$win.FindAll($Tree::Descendants,[System.Windows.Automation.PropertyCondition]::new($AE::ClassNameProperty,'Tab'))
    foreach($tab in $tabs){
        $button=@(Find-OfficialElements $tab $CT::Button | Where-Object {$_.Current.Name -eq '关闭'})
        @{close=$button[0];id=($tab.GetRuntimeId() -join '.');title=$tab.Current.Name}
    }
}
function Get-ArticleDate([string]$label) {
    $today=[DateTime]::Today
    if($label -match '^今天|^\d{1,2}:\d\d$|^\d+\s*(小时|分钟)前'){return $today.ToString('yyyy-MM-dd')}
    if($label -match '^昨天'){return $today.AddDays(-1).ToString('yyyy-MM-dd')}
    if($label -match '^前天'){return $today.AddDays(-2).ToString('yyyy-MM-dd')}
    if($label -match '^(?:星期|周)([日一二三四五六])'){
        $diff=([int]$today.DayOfWeek-'日一二三四五六'.IndexOf($Matches[1])+7)%7
        return $today.AddDays(-$diff).ToString('yyyy-MM-dd')
    }
    if($label -match '^(?:(\d{4})年)?(\d{1,2})月(\d{1,2})日'){
        $year=if($Matches[1]){[int]$Matches[1]}else{$today.Year}
        $date=[DateTime]::new($year,[int]$Matches[2],[int]$Matches[3])
        if(!$Matches[1] -and $date -gt $today){$date=$date.AddYears(-1)}
        return $date.ToString('yyyy-MM-dd')
    }
}
function Get-OfficialTitles($profile){
    $date=''
    foreach($el in Find-OfficialElements $profile.doc $CT::Button){
        $text=$el.Current.Name -replace '\s+',' '
        if($text -match '^(.+?) 阅读\s*[\d万.+]+'){
            $title=$Matches[1].Trim()
            $previous=$walker.GetPreviousSibling($el)
            # A pinned post or collection can sit between dated feed sections.
            if($previous.Current.Name -in @('全部','置顶')){$date=''}
            $day=Get-ArticleDate $previous.Current.Name
            if($day){$date=$day}
            @{title=$title;el=$el;day=$date;key=($date+'|'+$title)}
        }
    }
}
function Get-ExpandedOfficialTitles {
    # Long pushes collapse after the third headline. Verify each expansion in the same profile.
    $added=0
    $openedPins=$false
    while($true){
        Check-Idle
        $current=Get-Profile
        if(!$current -or $current.win.Current.NativeWindowHandle -ne $profile.win.Current.NativeWindowHandle){throw '主页已切换'}
        $rows=@(Get-OfficialTitles $current)
        # WeChat collapses the featured posts on repeat visits, independently of multi-post pushes.
        $pins=@(Find-OfficialElements $current.doc $CT::Button | Where-Object {
            $_.Current.ClassName -ceq 'featured-msg-collapse-bar' -and
            $_.Current.Name -match '^\s*\d+\s*个内容\s*$' -and
            $walker.GetPreviousSibling($_).Current.Name -ceq '置顶'
        })
        $more=@(Find-OfficialElements $current.doc $CT::Button | Where-Object {$_.Current.Name -match '^余下\s*\d+\s*篇$'})
        if($pins.Count -and !$openedPins){
            $more=$pins
            $openedPins=$true
        }
        if(!$more.Count){return $rows}
        if($added -ge 32){throw '仍有折叠推文未核对'}
        $expected=[int]([regex]::Match($more[0].Current.Name,'\d+').Value)
        if($expected -le 0){throw '折叠推文数量异常'}
        Invoke-OfficialButton $more[0]
        for($n=0;$n -lt 6;$n++){
            Start-Sleep -Milliseconds 200
            Check-Idle
            $after=@(Get-OfficialTitles $current)
            if($after.Count -ge $rows.Count+$expected){break}
        }
        if($after.Count -lt $rows.Count+$expected){throw '未能确认已展开的推文，请重试'}
        $added++
    }
}
function Get-TabIds {
    foreach($window in Get-OfficialWindows){
        if($window.Current.ClassName -in @('Chrome_WidgetWin_0','mmui::MainWindow')){
            foreach($tab in Get-OfficialTabs $window){$tab.id}
        }
    }
}
function Test-KnownArticle($entry){
    return [bool]@($record.articles.Values | Where-Object {
        $_.biz -ceq $biz -and !$_.unverified -and $_.title -ceq $entry.title -and
        (($_.date -eq $entry.day -and $entry.day) -or
         ($_.Contains('listedDate') -and $_.listedDate -eq $entry.day))
    }).Count
}
function Get-OfficialArticle($win,$title){
    foreach($doc in Find-OfficialElements $win $CT::Document){
        $url=Get-OfficialValue $doc
        if($url -notmatch '^https://mp\.weixin\.qq\.com/s\?'){continue}
        $q=[Web.HttpUtility]::ParseQueryString(([Uri]$url).Query)
        $actualBiz=$q['__biz']
        if($actualBiz -cnotmatch '^[A-Za-z0-9_+/=-]{5,90}$' -or ($expectedBiz -and $actualBiz -cne $expectedBiz) -or $q['mid'] -notmatch '^\d{1,20}$' -or $q['idx'] -notmatch '^\d{1,3}$' -or $q['sn'] -notmatch '^[0-9a-f]{32}$'){continue}
        if(($doc.Current.Name -replace '\s+',' ').Trim() -cne $title){continue}
        if(!$expectedBiz){$script:expectedBiz=$actualBiz;$record.profileBiz=$actualBiz}
        $link='https://mp.weixin.qq.com/s?__biz='+[Uri]::EscapeDataString($actualBiz)+'&mid='+$q['mid']+'&idx='+$q['idx']+'&sn='+$q['sn']
        if($q['chksm'] -match '^[0-9a-f]{8,80}$'){$link+='&chksm='+$q['chksm']}
        return @{title=$title;url=$link;biz=$biz;mid=$q['mid'];idx=$q['idx'];added=(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')}
    }
}
$lastTick=[WxIdle]::LastTick()
$startIdle=[WxIdle]::Millis()
$startPointer=[WxIdle]::Position()
Write-Verbose "start $startIdle"
function Get-MainHandles {
    $session=(Get-Process -Id $PID).SessionId
    $ids=@(Get-Process -Name Weixin -ErrorAction SilentlyContinue | Where-Object {$_.SessionId -eq $session} | ForEach-Object {$_.Id})
    if($ids.Count){
        foreach($hwnd in [WxIdle]::MainWindows($ids)){
            try{if($AE::FromHandle($hwnd).Current.ClassName -ceq 'mmui::MainWindow'){$hwnd}}catch{}
        }
    }
}
function Enter-OfficialProfile {
    $main=@(Get-MainHandles)
    if($main.Count -ne 1){throw '微信主窗口不可用'}
    $handle=$main[0]
    $script:wxHandle=$handle
    $script:restore=if(![WxIdle]::IsWindowVisible($handle)){0}elseif([WxIdle]::IsIconic($handle)){7}else{-1}
    Check-Idle
    if($restore -ge 0){[void][WxFocus]::ShowWindowAsync($handle,9);Start-Sleep -Milliseconds 650}
    $w=$AE::FromHandle($handle)
    if($w.Current.ClassName -ne 'mmui::MainWindow'){throw '微信主窗口不符'}
    $inputs=@(Find-OfficialElements $w $CT::Edit | Where-Object {$_.Current.Name -ceq '搜索'})
    if($inputs.Count -ne 1){throw '微信搜索不可用'}
    $box=$inputs[0].GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)
    if($box.Current.IsReadOnly -or $box.Current.Value.Length){throw '微信正在搜索'}
    Check-Idle
    try {
        $handle=[IntPtr]$w.Current.NativeWindowHandle
        if($w.Current.IsOffscreen){[void][WxFocus]::ShowWindowAsync($handle,9);Start-Sleep -Milliseconds 300}
        
        # The OS can decline foreground activation. UIA targets the exact edit control regardless.
        Check-Idle
        Invoke-TargetControl { $inputs[0].SetFocus() }
        Check-Idle
        if($box.Current.Value.Length){throw '搜索栏已改变'}
        if([WxFocus]::GetForegroundWindow() -ne $handle){Write-Output '仅使用指定窗口控件'}
        Invoke-TargetControl { $box.SetValue($Account) }
        Start-Sleep -Milliseconds 1900
        $matchesList=@(Find-OfficialElements $w $CT::ListItem | Where-Object {
            $_.Current.Name -ceq $Account -and $_.Current.AutomationId -ceq "search_item_$Account" -and
            $_.Current.ClassName -eq 'mmui::SearchContentCellView' -and $walker.GetPreviousSibling($_).Current.Name -eq '公众号'
        })
        if($matchesList.Count -ne 1 -or $box.Current.Value -cne $Account){throw "未唯一匹配公众号 hits=$($matchesList.Count) text=$($box.Current.Value -ceq $Account)"}
        Check-Idle
        $rect=$matchesList[0].Current.BoundingRectangle
        if($rect.IsEmpty -or $matchesList[0].Current.IsOffscreen){throw '公众号结果不可见'}
        $x=[int]($rect.X+$rect.Width/2);$y=[int]($rect.Y+$rect.Height/2)
        $popup=[WxIdle]::RootAt($x,$y)
        $hit=$AE::FromHandle($popup)
        if($hit.Current.ProcessId -ne $w.Current.ProcessId -or $hit.Current.ClassName -ne 'mmui::SearchContentPopover'){throw '非微信搜索弹层，停止'}
        Check-Idle
        Invoke-TargetControl { if(![WxIdle]::SelectResult($popup,$x,$y)){throw '搜索结果未命中微信，停止'} }
        Start-Sleep -Milliseconds 1600
    }finally{
        try{Check-Idle;if($box.Current.Value -ceq $Account){$box.SetValue('')}}catch{}
    }
}

$createdMutex=$false
$mutex=[Threading.Mutex]::new($true,'Local\WeimingPublicProfileRead',[ref]$createdMutex)
if(!$createdMutex){throw '已有进程正在读取'}
$record=@{articles=@{};reports=@{}}
if(Test-Path -LiteralPath $OutputPath){$record=Get-Content -Raw -Encoding utf8 -LiteralPath $OutputPath | ConvertFrom-Json -AsHashtable}
function Save-Official {
    $temp=$OutputPath+'.'+$PID+'.tmp'
    [IO.File]::WriteAllText($temp,($record|ConvertTo-Json -Depth 8),[Text.UTF8Encoding]::new($false))
    [IO.File]::Move($temp,$OutputPath,$true)
}
$profile=$null
if($record.profileUser){
    if($userName -and $record.profileUser -cne $userName){throw '公众号标识已变化'}
    $userName=$record.profileUser
}
if($record.profileBiz){
    if($expectedBiz -and $record.profileBiz -cne $expectedBiz){throw '公众号来源标识已变化'}
    $expectedBiz=$record.profileBiz
}
$old=$record.reports[$biz]
if(!$record.anchors){$record.anchors=@{}}
$report=@{at=(Get-Date -Format 'yyyy-MM-dd HH:mm:ss');status='检查中';titles=@();new=0;gaps=@($old.gaps | Where-Object {$_});source='desktop'}
$record.reports[$biz]=$report
$restore=-1
$opened=$null
$entries=@()

try{
    if($startIdle -lt ($IdleSeconds*1000)){throw '尚未空闲，已跳过'}
    Check-Idle
    if(!$RefreshProfile){$profile=Get-Profile}
    if(!$profile -or $RefreshProfile){
        $initial=@(Get-TabIds)
        Enter-OfficialProfile
        for($i=0;$i -lt 10;$i++){
            Check-Idle
            $profile=Get-Profile
            if($profile){
                $created=@(Get-OfficialTabs $profile.win | Where-Object {$_.id -notin $initial -and $_.close})
                if($created.Count -eq 1){$opened=$created[0].id;break}
            }
            Start-Sleep -Milliseconds 450
        }
        if(!$opened){throw '未确认新开的公众号主页'}
    }
    if(!$profile){throw '未进入指定号主页'}
    $anchors=$record.anchors[$biz]
    $overlap=$false
    $count=0
    $pages=if($History){30}else{6}
    $watchKeys=@()
    $historyBudget=[math]::Min(8,$Limit)
    for($page=0;$page -lt $pages;$page++){
        Check-Idle
        $entries=@(Get-ExpandedOfficialTitles)
        if(!$entries.Count){throw '没有读到文章列表'}
        $overlap=(!$anchors -or [bool]@($entries | Where-Object {$_.key -cin $anchors}).Count)
        if($overlap -and !$watchKeys.Count){$watchKeys=@($entries.key)}
        if($entries.Count -le $count -or $page -eq ($pages-1)){break}
        if($overlap -and (!$History -or @($entries | Where-Object {!(Test-KnownArticle $_)}).Count -ge $historyBudget)){break}
        $count=$entries.Count
        Check-Idle
        Invoke-TargetControl { $entries[-1].el.GetCurrentPattern([System.Windows.Automation.ScrollItemPattern]::Pattern).ScrollIntoView() }
        Start-Sleep -Milliseconds 1800
    }
    if(!$watchKeys.Count){$watchKeys=@($entries.key)}
    $report.titles=@($entries | Where-Object {$_.key -cin $watchKeys} | ForEach-Object {$_.title})
    $report.history=[bool]$History
    $report.loaded=$entries.Count
    $report.overlap=$overlap
    Save-Official
    if(!$record.failures){$record.failures=@{}}
    if(!$record.failures[$biz]){$record.failures[$biz]=@{}}
    # One unavailable post should not block newer posts or the rest of the history.
    $ordered=@($entries | Sort-Object -Stable -Property @{Expression={[int]$record.failures[$biz][$_.key]}})
    foreach($entry in $ordered){
        if($report.new -ge $Limit){break}
        $title=$entry.title
        if(Test-KnownArticle $entry){continue}
        if($entry.key -cnotin $watchKeys){
            if($historyBudget -le 0){break}
            $historyBudget--
        }
        $profile=Get-Profile
        if(!$profile){throw '主页已切换'}
        $win=$profile.win
        $target=@(Get-OfficialTitles $profile | Where-Object {$_.key -ceq $entry.key})
        if($target.Count -ne 1){continue}
        $before=@(Get-OfficialTabs $win)
        if($opened -and !@($before | Where-Object {$_.id -eq $opened -and $_.close}).Count){throw '主页标签已变化'}
        Check-Idle
        Invoke-OfficialButton $target[0].el
        $article=$null
        for($n=0;$n -lt 16;$n++){
            Start-Sleep -Milliseconds 500
            Check-Idle
            $article=Get-OfficialArticle $win $title
            if($article){break}
        }
        if(!$article){
            $record.failures[$biz][$entry.key]=1+[int]$record.failures[$biz][$entry.key]
            throw '未能确认文章标题或地址'
        }
        [void]$record.failures[$biz].Remove($entry.key)
        $article.date=$entry.day
        $article.listedDate=$entry.day
        $key=$biz+':'+$article.mid+':'+$article.idx
        if($record.articles[$key]){$article.added=$record.articles[$key].added}
        if($record.articles[$key].published){
            $article.published=$record.articles[$key].published
            $article.date=$article.published.Substring(0,10)
        }
        $record.articles[$key]=$article
        $report.new++
        Save-Official
        Write-Verbose '已确认一条文章链接'
        $after=@(Get-OfficialTabs $win)
        $created=@($after | Where-Object {$_.id -notin $before.id})
        if($created.Count -ne 1 -or !$created[0].close -or $after.Count -ne $before.Count+1){throw '无法确定新开的文章标签'}
        if(!(Get-OfficialArticle $win $title)){throw '当前标签已变化'}
        Invoke-OfficialButton $created[0].close
        Start-Sleep -Milliseconds 650
    }
    $report.status=if($overlap){'已核对可见列表'}else{'未衔接上次主页，可能有漏篇'}
} catch {
    $report.status=if($_.Exception.Message.Length -lt 50){$_.Exception.Message}else{'微信窗口不可用'}
}finally{
    try{
        if($opened){
            Check-Idle
            $current=Get-Profile
            if($current){
                $ours=@(Get-OfficialTabs $current.win | Where-Object {$_.id -eq $opened -and $_.close})
                if($ours.Count -eq 1){Invoke-OfficialButton $ours[0].close;Write-Output '已关闭本次新开的主页'}
            }
        }
    }catch{}
    try{
        Check-Idle
        if($restore -ge 0 -and $wxHandle -in @(Get-MainHandles)){
            Check-Idle
            [void][WxFocus]::ShowWindowAsync($wxHandle,$restore)
            Start-Sleep -Milliseconds 450
            Write-Output "restore=$restore visible=$([WxIdle]::IsWindowVisible($wxHandle))"
        }
    }catch{}
    if($entries.Count){
        $pending=@($entries | Where-Object {!(Test-KnownArticle $_) -or @($entries.key -ceq $_.key).Count -gt 1})
        $report.gaps=@($pending | Where-Object {!$watchKeys.Count -or $_.key -cin $watchKeys} | ForEach-Object {$_.title})
        if($History){
            if(!$record.history){$record.history=@{}}
            $record.history[$biz]=@{at=$report.at;loaded=$entries.Count;oldest=$entries[-1].day;remaining=@($pending | ForEach-Object {$_.title})}
        }
        if($report.gaps.Count -and $report.status -eq '已核对可见列表'){$report.status='主页仍有未确认的文章'}
        if($report.status -eq '已核对可见列表'){
            $record.anchors[$biz]=@($entries | Where-Object {$_.day} | Select-Object -First 4 | ForEach-Object {$_.key})
        }
    }
    Save-Official
    Write-Output "$($report.status) listed=$($report.titles.Count) new=$($report.new) gaps=$($report.gaps.Count)"
}
if($report.status -ne '已核对可见列表'){exit 2}
