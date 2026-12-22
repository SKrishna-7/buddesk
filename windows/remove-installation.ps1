# Executed from the uninstaller's private temp directory.
$ErrorActionPreference = 'Stop'
$local = [Environment]::GetFolderPath('LocalApplicationData')
if (-not [IO.Path]::IsPathRooted($local)) { throw 'LocalAppData unavailable' }
$root = Join-Path $local 'Programs\BudDesk'

function Assert-OrdinaryItem($item) {
    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw "Refusing to remove an installation containing a reparse point: $($item.FullName)"
    }
}

function Remove-OrdinaryTree($item) {
    Assert-OrdinaryItem $item
    if ($item -is [IO.DirectoryInfo]) {
        foreach ($child in $item.GetFileSystemInfos()) { Remove-OrdinaryTree $child }
        $item.Delete($false)
    } else {
        $item.IsReadOnly = $false
        $item.Delete()
    }
}

$directory = [IO.DirectoryInfo]::new($root)
for ($parent = $directory.Parent; $parent; $parent = $parent.Parent) {
    Assert-OrdinaryItem $parent
}
if ($directory.Exists) { Remove-OrdinaryTree $directory }
