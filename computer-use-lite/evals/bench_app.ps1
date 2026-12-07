param(
    [string]$ReadyFile = ""
)

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public class CuDpi {
    [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
}
"@
[void][CuDpi]::SetProcessDPIAware()
[System.Windows.Forms.Application]::EnableVisualStyles()

$form = New-Object System.Windows.Forms.Form
$form.Text = "CU Eval 靶场"
$form.Font = New-Object System.Drawing.Font("Microsoft YaHei UI", 10)
$form.Size = New-Object System.Drawing.Size(1280, 960)
$form.StartPosition = "Manual"
$form.Location = New-Object System.Drawing.Point(80, 60)

$left = New-Object System.Windows.Forms.Panel
$left.Location = New-Object System.Drawing.Point(12, 12)
$left.Size = New-Object System.Drawing.Size(640, 880)
$form.Controls.Add($left)

$right = New-Object System.Windows.Forms.FlowLayoutPanel
$right.Location = New-Object System.Drawing.Point(664, 12)
$right.Size = New-Object System.Drawing.Size(580, 880)
$right.AutoScroll = $true
$right.AccessibleName = "高频控件基准区"
$form.Controls.Add($right)

$statusLabel = New-Object System.Windows.Forms.Label
$statusLabel.Text = "状态: 尚未提交"
$statusLabel.Location = New-Object System.Drawing.Point(6, 6)
$statusLabel.Size = New-Object System.Drawing.Size(460, 22)
$left.Controls.Add($statusLabel)

$y = 34
$fieldSpecs = @(
    @{ Name = "姓名"; Password = $false },
    @{ Name = "城市"; Password = $false },
    @{ Name = "备注说明"; Password = $false },
    @{ Name = "登录密码"; Password = $true }
)
foreach ($spec in $fieldSpecs) {
    $lbl = New-Object System.Windows.Forms.Label
    $lbl.Text = $spec.Name
    $lbl.Location = New-Object System.Drawing.Point(6, ($y + 4))
    $lbl.Size = New-Object System.Drawing.Size(110, 28)
    $left.Controls.Add($lbl)

    $tb = New-Object System.Windows.Forms.TextBox
    $tb.Name = $spec.Name
    $tb.AccessibleName = $spec.Name
    $tb.Location = New-Object System.Drawing.Point(124, $y)
    $tb.Size = New-Object System.Drawing.Size(480, 32)
    if ($spec.Password) {
        $tb.UseSystemPasswordChar = $true
    }
    $left.Controls.Add($tb)
    $y += 40
}

$bodyLbl = New-Object System.Windows.Forms.Label
$bodyLbl.Text = "多行正文"
$bodyLbl.Location = New-Object System.Drawing.Point(6, $y)
$bodyLbl.Size = New-Object System.Drawing.Size(110, 28)
$left.Controls.Add($bodyLbl)

$bodyBox = New-Object System.Windows.Forms.TextBox
$bodyBox.AccessibleName = "多行正文"
$bodyBox.Multiline = $true
$bodyBox.Location = New-Object System.Drawing.Point(124, $y)
$bodyBox.Size = New-Object System.Drawing.Size(480, 80)
$left.Controls.Add($bodyBox)
$y += 92

$agreeCb = New-Object System.Windows.Forms.CheckBox
$agreeCb.Text = "同意接收通知"
$agreeCb.AccessibleName = "同意接收通知"
$agreeCb.Location = New-Object System.Drawing.Point(6, $y)
$agreeCb.Size = New-Object System.Drawing.Size(280, 32)
$agreeCb.Add_CheckedChanged({
    $state = if ($agreeCb.Checked) { "开启" } else { "关闭" }
    $statusLabel.Text = "状态: 通知=$state"
})
$left.Controls.Add($agreeCb)
$y += 40

$script:dblCount = 0
$dblLabel = New-Object System.Windows.Forms.Label
$dblLabel.Text = "双击次数: 0"
$dblLabel.Location = New-Object System.Drawing.Point(165, ($y + 6))
$dblLabel.Size = New-Object System.Drawing.Size(150, 28)
$left.Controls.Add($dblLabel)

$dblBtn = New-Object System.Windows.Forms.Button
$dblBtn.Text = "双击计数"
$dblBtn.AccessibleName = "双击计数"
$dblBtn.Location = New-Object System.Drawing.Point(6, $y)
$dblBtn.Size = New-Object System.Drawing.Size(150, 36)
$dblBtn.Add_DoubleClick({
    $script:dblCount += 1
    $dblLabel.Text = "双击次数: $($script:dblCount)"
})
$left.Controls.Add($dblBtn)

$ctxLabel = New-Object System.Windows.Forms.Label
$ctxLabel.Text = "右键状态: 无"
$ctxLabel.Location = New-Object System.Drawing.Point(485, ($y + 6))
$ctxLabel.Size = New-Object System.Drawing.Size(140, 28)
$left.Controls.Add($ctxLabel)

$ctxMenu = New-Object System.Windows.Forms.ContextMenuStrip
$mi1 = $ctxMenu.Items.Add("复制测试项")
$mi1.Add_Click({ $ctxLabel.Text = "右键状态: 已复制" })
$mi2 = $ctxMenu.Items.Add("标记完成")
$mi2.Add_Click({ $ctxLabel.Text = "右键状态: 已完成" })

$rclickBtn = New-Object System.Windows.Forms.Button
$rclickBtn.Text = "右键菜单区"
$rclickBtn.AccessibleName = "右键菜单区"
$rclickBtn.Location = New-Object System.Drawing.Point(325, $y)
$rclickBtn.Size = New-Object System.Drawing.Size(150, 36)
$rclickBtn.ContextMenuStrip = $ctxMenu
$left.Controls.Add($rclickBtn)
$y += 46

$driftPanel = New-Object System.Windows.Forms.FlowLayoutPanel
$driftPanel.FlowDirection = "TopDown"
$driftPanel.Location = New-Object System.Drawing.Point(6, $y)
$driftPanel.Size = New-Object System.Drawing.Size(610, 175)
$left.Controls.Add($driftPanel)

$actionRow = New-Object System.Windows.Forms.FlowLayoutPanel
$actionRow.Size = New-Object System.Drawing.Size(580, 44)

$submitBtn = New-Object System.Windows.Forms.Button
$submitBtn.Text = "提交申请"
$submitBtn.AccessibleName = "提交申请"
$submitBtn.Size = New-Object System.Drawing.Size(140, 36)
$submitBtn.Add_Click({ $statusLabel.Text = "状态: 已提交" })
$actionRow.Controls.Add($submitBtn)

$deleteBtn = New-Object System.Windows.Forms.Button
$deleteBtn.Text = "删除草稿"
$deleteBtn.AccessibleName = "删除草稿"
$deleteBtn.Size = New-Object System.Drawing.Size(140, 36)
$deleteBtn.Add_Click({ $statusLabel.Text = "状态: 已删除草稿" })
$actionRow.Controls.Add($deleteBtn)

$driftBtn = New-Object System.Windows.Forms.Button
$driftBtn.Text = "插入干扰行"
$driftBtn.AccessibleName = "插入干扰行"
$driftBtn.Size = New-Object System.Drawing.Size(150, 36)
$driftBtn.Add_Click({
    for ($i = 1; $i -le 5; $i++) {
        $dl = New-Object System.Windows.Forms.Label
        $dl.Text = "干扰行 $i"
        $dl.Size = New-Object System.Drawing.Size(120, 18)
        $driftPanel.Controls.Add($dl)
        $driftPanel.Controls.SetChildIndex($dl, 1)
    }
})

$driftPanel.Controls.Add($driftBtn)
$driftPanel.Controls.Add($actionRow)
$y += 182

$listBox = New-Object System.Windows.Forms.ListBox
$listBox.AccessibleName = "滚动列表"
$listBox.Location = New-Object System.Drawing.Point(6, $y)
$listBox.Size = New-Object System.Drawing.Size(600, 260)
for ($i = 1; $i -le 80; $i++) {
    [void]$listBox.Items.Add(("条目 {0:D2}" -f $i))
}
$left.Controls.Add($listBox)

for ($r = 1; $r -le 40; $r++) {
    for ($c = 1; $c -le 6; $c++) {
        $cell = New-Object System.Windows.Forms.Label
        $cell.Text = "格$r-$c"
        $cell.Size = New-Object System.Drawing.Size(84, 24)
        $right.Controls.Add($cell)
    }
}

$form.Add_Shown({
    if ($ReadyFile -ne "") {
        $dir = Split-Path -Parent $ReadyFile
        if ($dir -and -not (Test-Path $dir)) {
            New-Item -ItemType Directory -Path $dir -Force | Out-Null
        }
        [System.IO.File]::WriteAllText($ReadyFile, "ready`n", [System.Text.Encoding]::UTF8)
    }
})

[void]$form.ShowDialog()
