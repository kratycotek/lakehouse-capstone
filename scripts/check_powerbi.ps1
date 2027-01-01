# Run the DAX query from the input in the open Power BI Desktop, and print its rows separated by tabs.
$ErrorActionPreference = 'Stop'
$ports = Get-ChildItem "$env:LOCALAPPDATA\Microsoft\Power BI Desktop\AnalysisServicesWorkspaces" -Recurse -Filter msmdsrv.port.txt -ErrorAction SilentlyContinue
if (-not $ports) { [Console]::Error.WriteLine('Open the project in Power BI Desktop first'); exit 1 }
$port = (Get-Content ($ports | Sort-Object LastWriteTime | Select-Object -Last 1).FullName -Encoding Unicode).Trim()
Add-Type -Path 'C:\Program Files\Microsoft Power BI Desktop\bin\Microsoft.PowerBI.AdomdClient.dll'
$connection = New-Object Microsoft.AnalysisServices.AdomdClient.AdomdConnection("Data Source=localhost:$port")
try {
    $connection.Open()
    $command = $connection.CreateCommand()
    $command.CommandText = [Console]::In.ReadToEnd()
    $reader = $command.ExecuteReader()
    while ($reader.Read()) {
        $cells = for ($i = 0; $i -lt $reader.FieldCount; $i++) {
            $value = $reader.GetValue($i)
            if ($null -eq $value) { '' }
            elseif ($value -is [datetime]) { $value.ToString('yyyy-MM-dd') }
            else { [Convert]::ToString($value, [Globalization.CultureInfo]::InvariantCulture) }
        }
        [Console]::Out.WriteLine($cells -join "`t")
    }
} catch { [Console]::Error.WriteLine($_.Exception.Message); exit 1 } finally { $connection.Close() }
