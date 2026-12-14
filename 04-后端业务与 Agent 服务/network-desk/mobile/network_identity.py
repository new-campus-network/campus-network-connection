"""Public Android connectivity APIs; no location/SSID access is required."""
import os

def current():
    if not os.environ.get('ANDROID_ARGUMENT'):
        return None
    from jnius import autoclass
    context = autoclass('org.kivy.android.PythonService').mService
    if context is None:
        context = autoclass('org.kivy.android.PythonActivity').mActivity
    manager = context.getSystemService('connectivity')
    network = manager.getActiveNetwork()
    if network is None:
        return None
    capabilities = manager.getNetworkCapabilities(network)
    if capabilities is None or not capabilities.hasTransport(1):
        return None
    properties = manager.getLinkProperties(network)
    routes = properties.getRoutes() if properties else None
    gateways = []
    if routes:
        for index in range(routes.size()):
            gateway = routes.get(index).getGateway()
            if gateway is not None and not gateway.isAnyLocalAddress():
                gateways.append(str(gateway.getHostAddress()))
    return {'network':str(network.toString()),'gateways':sorted(set(gateways))}
