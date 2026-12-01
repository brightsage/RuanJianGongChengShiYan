# Run a local presentation instance. Database files and logs are kept under build/.
[CmdletBinding()]
param(
    [ValidateRange(1024, 65535)][int]$Port = 8094,
    [ValidateRange(1024, 65535)][int]$DbPort = 33869,
    [string]$Server = 'cmake-build-debug/platform_server.exe',
    [string]$MySqlRoot = $env:MYSQL_ROOT,
    [string]$CTest,
    [string]$AdminPassword = 'LocalDemo8094!'
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
if (-not [IO.Path]::IsPathRooted($Server)) { $Server = Join-Path $repo $Server }
if (-not (Test-Path -LiteralPath $Server -PathType Leaf)) {
    throw 'Build platform_server first, or pass its executable path with -Server.'
}
$Server = (Resolve-Path -LiteralPath $Server).Path
if (-not $MySqlRoot) {
    $MySqlRoot = Join-Path $env:LOCALAPPDATA 'Programs/mysql-8.4.13/mysql-8.4.13-winx64'
}
$mysql = Join-Path $MySqlRoot 'bin/mysql.exe'
$mysqld = Join-Path $MySqlRoot 'bin/mysqld.exe'
if (-not (Test-Path -LiteralPath $mysql) -or -not (Test-Path -LiteralPath $mysqld)) {
    throw 'MySQL 8.4 was not found. Pass the MySQL installation directory with -MySqlRoot.'
}
if ($Port -eq $DbPort) { throw 'The web and MySQL ports must be different.' }
if ($AdminPassword.Length -lt 12) { throw 'The demo admin password must be at least 12 characters.' }
if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
    throw "Web port $Port is already in use. Choose another -Port or stop the existing server."
}
$python = Get-Command py.exe -ErrorAction SilentlyContinue
if (-not $python) { throw 'Python 3 and the Windows Python launcher (py.exe) are required.' }

$state = Join-Path $repo "build/presentation-$DbPort"
$data = Join-Path $state 'mysql'
$passwordFile = Join-Path $state 'mysql-password.txt'
$initFile = Join-Path $state 'mysql-startup.sql'
$dbLog = Join-Path $state 'mysql.log'
$dbName = 'student_platform_presentation'
if (-not (Test-Path -LiteralPath $state)) {
    $null = New-Item -ItemType Directory -Path $state -Force
}
if (-not (Test-Path -LiteralPath $passwordFile)) {
    [IO.File]::WriteAllText($passwordFile, [Guid]::NewGuid().ToString('N'))
}
$dbPassword = [IO.File]::ReadAllText($passwordFile).Trim()
if ($dbPassword -notmatch '^[a-f0-9]{32}$') { throw "Invalid demo database password file: $passwordFile" }

$demoEnv = @{
    MYSQL_PWD = $dbPassword
    PLATFORM_DB_HOST = '127.0.0.1'
    PLATFORM_DB_PORT = [string]$DbPort
    PLATFORM_DB_USER = 'root'
    PLATFORM_DB_PASSWORD = $dbPassword
    PLATFORM_DB_NAME = $dbName
    PLATFORM_ADMIN_PASSWORD = $AdminPassword
    PLATFORM_CAREER_DEMO = '0'
    PLATFORM_DB_URL = $null
    PLATFORM_TEST_DB = $null
    PYTHONIOENCODING = 'utf-8'
}
$previous = @{}
foreach ($key in $demoEnv.Keys) {
    $previous[$key] = [Environment]::GetEnvironmentVariable($key, 'Process')
    [Environment]::SetEnvironmentVariable($key, $demoEnv[$key], 'Process')
}

$mysqlArgs = @('--no-defaults', '--protocol=tcp', '--host=127.0.0.1', "--port=$DbPort",
    '--user=root', '--connect-timeout=2')
try {
    if (-not (Get-NetTCPConnection -LocalPort $DbPort -State Listen -ErrorAction SilentlyContinue)) {
        if (-not (Test-Path -LiteralPath (Join-Path $data 'mysql'))) {
            & $mysqld --no-defaults --initialize-insecure "--basedir=$MySqlRoot" "--datadir=$data" "--log-error=$dbLog"
            if ($LASTEXITCODE -ne 0) { throw "MySQL initialization failed. See $dbLog" }
        }
        # Set the dedicated instance's root password before accepting connections.
        [IO.File]::WriteAllText($initFile, "ALTER USER 'root'@'localhost' IDENTIFIED BY '$dbPassword';")
        $dbArgs = @('--no-defaults', "`"--basedir=$MySqlRoot`"", "`"--datadir=$data`"", "--port=$DbPort",
            '--bind-address=127.0.0.1', '--skip-log-bin', '--mysqlx=OFF', "`"--log-error=$dbLog`"",
            "`"--init-file=$initFile`"")
        $database = Start-Process -FilePath $mysqld -ArgumentList $dbArgs -WindowStyle Hidden -PassThru
    }
    $ready = $false
    for ($attempt = 0; $attempt -lt 30; ++$attempt) {
        $actualDir = $null
        try {
            $actualDir = & $mysql @mysqlArgs --batch --raw --skip-column-names --execute='SELECT @@datadir' 2>$null
        } catch {
            # The listener may not be ready yet, especially under Windows PowerShell.
        }
        if ($LASTEXITCODE -eq 0 -and $actualDir) {
            if ([IO.Path]::GetFullPath($actualDir).TrimEnd('\', '/') -ne [IO.Path]::GetFullPath($data)) {
                throw "MySQL port $DbPort belongs to another instance."
            }
            $ready = $true
            break
        }
        if (-not $database -or $database.HasExited) { break }
        Start-Sleep -Seconds 1
    }
    if (-not $ready) { throw "Could not connect to the presentation MySQL on $DbPort. See $dbLog" }
    if (Test-Path -LiteralPath $initFile) { Remove-Item -LiteralPath $initFile }
    & $mysql @mysqlArgs "--execute=CREATE DATABASE IF NOT EXISTS $dbName CHARACTER SET utf8mb4"
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the presentation database.' }

    if ($CTest) {
        & $CTest --test-dir (Split-Path -Parent $Server) --output-on-failure
        if ($LASTEXITCODE -ne 0) { throw 'CTest failed.' }
    }

    $stdout = Join-Path $state "server-$Port.log"
    $stderr = Join-Path $state "server-$Port.err"
    $app = Start-Process -FilePath $Server -ArgumentList "$Port" -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput $stdout -RedirectStandardError $stderr
    $url = "http://127.0.0.1:$Port"
    $ready = $false
    for ($attempt = 0; $attempt -lt 15 -and -not $app.HasExited; ++$attempt) {
        try {
            $ready = (Invoke-RestMethod "$url/api/health" -TimeoutSec 2).status -eq 'ok'
            if ($ready) { break }
        } catch {
            Start-Sleep -Seconds 1
        }
    }
    if (-not $ready) { throw "platform_server failed to start. See $stderr" }
    & $python.Source -3 (Join-Path $PSScriptRoot 'e2e_demo.py') $Port
    if ($LASTEXITCODE -ne 0) { throw "The demonstration stopped. The server is still available at $url." }
    Write-Host "Demo admin: admin / $AdminPassword"
    Write-Host "Other demo accounts: password e2e-user-password"
    Write-Host "Server PID: $($app.Id). Stop it before reusing the same web port."
} finally {
    if (Test-Path -LiteralPath $initFile) { Remove-Item -LiteralPath $initFile }
    foreach ($key in $previous.Keys) {
        [Environment]::SetEnvironmentVariable($key, $previous[$key], 'Process')
    }
}
