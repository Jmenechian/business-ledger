function Test-LedgerPrivateIPv4 {
    param([string]$Address)
    $parsed = $null
    if (-not [Net.IPAddress]::TryParse($Address, [ref]$parsed)) { return $false }
    if ($parsed.AddressFamily -ne [Net.Sockets.AddressFamily]::InterNetwork -or $parsed.ToString() -ne $Address) { return $false }
    $bytes = $parsed.GetAddressBytes()
    return ($bytes[0] -eq 10 -or ($bytes[0] -eq 172 -and $bytes[1] -ge 16 -and $bytes[1] -le 31) -or ($bytes[0] -eq 192 -and $bytes[1] -eq 168))
}

function Get-LedgerLanAddress {
    param([string]$Address)
    $adapters = @(Get-NetAdapter -ErrorAction Stop | Where-Object { $_.Status -eq 'Up' })
    $candidates = @(foreach ($adapter in $adapters) {
        # An active adapter may have no usable IPv4 (VPN, Hyper-V, Bluetooth); skip it.
        $addresses = @(Get-NetIPAddress -InterfaceIndex $adapter.InterfaceIndex -AddressFamily IPv4 -AddressState Preferred -ErrorAction SilentlyContinue)
        foreach ($item in $addresses) {
            if (Test-LedgerPrivateIPv4 $item.IPAddress) {
                [pscustomobject]@{
                    IPAddress = $item.IPAddress
                    InterfaceAlias = $item.InterfaceAlias
                    InterfaceIndex = [int]$adapter.InterfaceIndex
                    Hardware = ($adapter.HardwareInterface -eq $true)
                }
            }
        }
    })
    $candidates = @($candidates | Sort-Object IPAddress -Unique)
    if ($candidates.Count -eq 0) {
        throw 'No se encontro una IPv4 privada activa (10.x, 172.16-31.x o 192.168.x). Revisa que la PC este conectada a la red local.'
    }
    if ($Address) {
        if (-not ($candidates | Where-Object { $_.IPAddress -eq $Address })) {
            throw 'La direccion elegida no pertenece a una interfaz activa de la red local.'
        }
        return $Address
    }
    if ($candidates.Count -eq 1) { return $candidates[0].IPAddress }

    # VPN and virtual adapters are not hardware interfaces; prefer real Wi-Fi/Ethernet when present.
    $hardware = @($candidates | Where-Object { $_.Hardware })
    $pool = if ($hardware.Count -gt 0) { $hardware } else { $candidates }
    if ($pool.Count -eq 1) { return (Select-LedgerAutomaticAddress $pool[0] $candidates.Count) }

    # Among those, prefer the adapter Windows uses for outbound traffic (live routes only).
    $routeMetrics = @(foreach ($route in (Get-NetRoute -DestinationPrefix '0.0.0.0/0' -PolicyStore ActiveStore -ErrorAction SilentlyContinue)) {
        $ipInterface = Get-NetIPInterface -InterfaceIndex $route.InterfaceIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue |
            Select-Object -First 1
        if ($null -ne $ipInterface -and ($pool | Where-Object { $_.InterfaceIndex -eq [int]$route.InterfaceIndex })) {
            [pscustomobject]@{
                InterfaceIndex = [int]$route.InterfaceIndex
                Metric = [int]$route.RouteMetric + [int]$ipInterface.InterfaceMetric
            }
        }
    })
    if ($routeMetrics.Count -gt 0) {
        $bestMetric = ($routeMetrics | Measure-Object -Property Metric -Minimum).Minimum
        $bestInterfaces = @($routeMetrics | Where-Object { $_.Metric -eq $bestMetric } |
            Select-Object -ExpandProperty InterfaceIndex -Unique)
        if ($bestInterfaces.Count -eq 1) {
            $preferred = @($pool | Where-Object { $_.InterfaceIndex -eq $bestInterfaces[0] })
            if ($preferred.Count -eq 1) { return (Select-LedgerAutomaticAddress $preferred[0] $candidates.Count) }
        }
    }

    Write-Host 'Elegi la direccion de la red compartida con las otras PCs y celulares:'
    for ($index = 0; $index -lt $candidates.Count; $index++) {
        Write-Host ("{0}. {1} ({2})" -f ($index + 1), $candidates[$index].IPAddress, $candidates[$index].InterfaceAlias)
    }
    $answer = Read-Host 'Numero de direccion'
    $selection = 0
    if (-not [int]::TryParse($answer, [ref]$selection) -or $selection -lt 1 -or $selection -gt $candidates.Count) {
        throw 'Seleccion de red no valida.'
    }
    return $candidates[$selection - 1].IPAddress
}

function Select-LedgerAutomaticAddress {
    param($Candidate, [int]$Total)
    Write-Host ("Red elegida automaticamente: {0} ({1}) entre {2} direcciones." -f $Candidate.IPAddress, $Candidate.InterfaceAlias, $Total)
    Write-Host 'Si no es la red de los celulares, ejecuta con -DireccionLAN <ip>.'
    return $Candidate.IPAddress
}
