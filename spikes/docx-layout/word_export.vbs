Option Explicit
Dim app, doc, pdfPath, docPath
docPath = WScript.Arguments(0)
pdfPath = WScript.Arguments(1)
Set app = GetObject(, "Word.Application")
app.Visible = False
app.DisplayAlerts = 0
Set doc = app.Documents.Open(docPath, False, True)
doc.ExportAsFixedFormat pdfPath, 17
WScript.Echo "pages=" & doc.ComputeStatistics(2)
doc.Close 0
app.Quit
