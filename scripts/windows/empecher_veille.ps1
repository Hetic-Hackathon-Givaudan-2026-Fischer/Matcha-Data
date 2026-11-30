# Empêche la mise en veille du PC quand il est branché, pour que la collecte de nuit (3 h) ne soit plus coupée.
# À lancer UNE fois : clic droit sur ce fichier > « Exécuter avec PowerShell » (accepter la demande administrateur).
# Sur batterie, rien ne change : le PC se met en veille normalement.

if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Start-Process powershell -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""
    exit
}

Write-Host "1/3 Pas de veille ni d'hibernation quand le PC est branché"
powercfg /change standby-timeout-ac 0
powercfg /change hibernate-timeout-ac 0

Write-Host "2/3 Fermer l'écran ne met plus le PC en veille quand il est branché ; réveils programmés autorisés"
powercfg /setacvalueindex SCHEME_CURRENT SUB_BUTTONS LIDACTION 0
powercfg /setacvalueindex SCHEME_CURRENT SUB_SLEEP RTCWAKE 1
powercfg /setactive SCHEME_CURRENT

Write-Host "3/3 Les tâches FlavorTrends peuvent réveiller le PC"
foreach ($n in 'Collecte quotidienne', 'Presse toutes les 4 h', 'Contrôle de fraîcheur') {
    try {
        $t = Get-ScheduledTask -TaskPath '\FlavorTrends\' -TaskName $n -ErrorAction Stop
        $t.Settings.WakeToRun = $true
        Set-ScheduledTask -InputObject $t -ErrorAction Stop | Out-Null
        Write-Host "   $n : OK"
    } catch {
        Write-Host "   $n : ERREUR $($_.Exception.Message)"
    }
}
Write-Host ""
Write-Host "Terminé. Pour revenir en arrière : Paramètres > Système > Alimentation."
Read-Host "Appuyez sur Entrée pour fermer"
