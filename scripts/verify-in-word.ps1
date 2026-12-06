<#
.SYNOPSIS
    Open a loyaltex-generated .docx in Microsoft Word (invisibly, read-only) and verify it.

.DESCRIPTION
    Reports what Word itself sees (native equations, hyperlinks, footnotes, images,
    Source Manager entries), re-computes every field except the TOC and lists any number
    Word would change, then exports a PDF for visual inspection. The document is never
    saved. Requires Windows with Microsoft Word installed.

.EXAMPLE
    loyaltex examples/paper.tex -o $env:TEMP\paper.docx
    powershell -File scripts/verify-in-word.ps1 -Docx $env:TEMP\paper.docx -Pdf $env:TEMP\paper.pdf
#>
param(
    [Parameter(Mandatory = $true)][string]$Docx,
    [string]$Pdf = ""
)
$ErrorActionPreference = "Stop"
$Docx = (Resolve-Path $Docx).Path
$word = New-Object -ComObject Word.Application
$word.Visible = $false
$word.DisplayAlerts = 0
$exitCode = 0
try {
    $doc = $word.Documents.Open($Docx, $false, $true, $false)
    "Compatibility mode : " + $doc.CompatibilityMode + "  (15 = current Word, equations editable)"
    "Native equations   : " + $doc.OMaths.Count
    "Hyperlinks         : " + $doc.Hyperlinks.Count
    "Footnotes          : " + $doc.Footnotes.Count
    "Tables             : " + $doc.Tables.Count
    "Images             : " + $doc.InlineShapes.Count
    "Word sources       : " + $doc.Bibliography.Sources.Count
    $changed = 0
    $checked = 0
    foreach ($f in $doc.Fields) {
        $code = $f.Code.Text.Trim()
        if ($code.StartsWith("TOC") -or $code.StartsWith("PAGE") -or $code.Contains("_Toc")) { continue }
        $before = $f.Result.Text
        [void]$f.Update()
        $checked++
        if ($f.Result.Text -ne $before) {
            $changed++
            "  CHANGED  $code : '$before' -> '" + $f.Result.Text + "'"
        }
    }
    "Fields re-computed : $checked, changed by Word: $changed"
    if ($changed -gt 0) { $exitCode = 1 }
    if ($Pdf -ne "") {
        $doc.ExportAsFixedFormat($Pdf, 17)
        "PDF written        : $Pdf"
    }
    $doc.Close([ref]0)
} catch {
    "ERROR: " + $_.Exception.Message
    $exitCode = 2
} finally {
    $word.Quit()
    # Releasing Word's COM object lets Word exit; Marshal is used for nothing else.
    [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($word)  # DevSkim: ignore DS104456
}
exit $exitCode
