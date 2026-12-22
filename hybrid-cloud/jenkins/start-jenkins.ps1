<#
Starts Jenkins for Cirrus on this computer only (http://127.0.0.1:8090).
The first run downloads Java 21, Jenkins and its plugins into %USERPROFILE%\.cirrus.
Keep the window open; press Ctrl+C to stop Jenkins.
#>
param(
    [string]$JenkinsHome = "$HOME\.cirrus\jenkins",
    [int]$Port = 8090,
    [string]$Region = "ap-south-1",
    [string[]]$ExtraJavaArgs = @()
)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$tools = "$HOME\.cirrus\tools"
New-Item -ItemType Directory -Force $tools, "$tools\tmp", "$JenkinsHome\init.groovy.d" | Out-Null

# Downloads a file and refuses it unless its SHA-256 matches.
function Get-VerifiedFile($Url, $Sha256, $Path) {
    if (Test-Path $Path) { return }
    Write-Host "Downloading $Url"
    Invoke-WebRequest $Url -OutFile "$Path.part" -UseBasicParsing
    if ((Get-FileHash "$Path.part").Hash -ne $Sha256) {
        Remove-Item "$Path.part"
        throw "Checksum mismatch for $Url"
    }
    Move-Item "$Path.part" $Path
}
function Get-Checksum($Url) {
    $text = (New-Object Net.WebClient).DownloadString($Url)
    return ($text.Trim() -split "\s+")[0]
}

# Jenkins supports Java 21 and 25, not whichever version happens to be installed.
$java = Get-ChildItem "$tools\jre\*\bin\java.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $java) {
    $api = "https://api.adoptium.net/v3/assets/latest/21/hotspot?os=windows&architecture=x64&image_type=jre"
    $package = (Invoke-RestMethod $api)[0].binary.package
    Get-VerifiedFile $package.link $package.checksum "$tools\jre.zip"
    Expand-Archive "$tools\jre.zip" "$tools\jre" -Force
    $java = Get-ChildItem "$tools\jre\*\bin\java.exe" | Select-Object -First 1
}

$war = "$tools\jenkins.war"
if (-not (Test-Path $war)) {
    $version = (New-Object Net.WebClient).DownloadString("https://updates.jenkins.io/stable/latestCore.txt").Trim()
    $base = "https://get.jenkins.io/war-stable/$version/jenkins.war"
    Get-VerifiedFile $base (Get-Checksum "$base.sha256") $war
}

$manager = "$tools\plugin-manager.jar"
if (-not (Test-Path $manager)) {
    $base = "https://github.com/jenkinsci/plugin-installation-manager-tool/releases/download/2.17.0/jenkins-plugin-manager-2.17.0.jar"
    Get-VerifiedFile $base (Get-Checksum "$base.sha256") $manager
}
if (-not (Test-Path "$JenkinsHome\plugins\workflow-aggregator.jpi")) {
    Write-Host "Installing plugins"
    & $java.FullName -jar $manager --war $war --plugin-file "$PSScriptRoot\plugins.txt" --plugin-download-directory "$JenkinsHome\plugins"
    if ($LASTEXITCODE) { throw "Plugin installation failed" }
}

Copy-Item "$PSScriptRoot\init.groovy.d\*" "$JenkinsHome\init.groovy.d" -Force
$env:JENKINS_HOME = $JenkinsHome
$env:AWS_DEFAULT_REGION = $Region
Write-Host "Jenkins is starting at http://127.0.0.1:$Port"
# Java's internal sockets can fail in the default Windows temp folder, so use our own.
& $java.FullName @ExtraJavaArgs "-Djdk.net.unixdomain.tmpdir=$tools\tmp" "-Dfile.encoding=UTF-8" -jar $war --httpListenAddress=127.0.0.1 --httpPort=$Port
exit $LASTEXITCODE
