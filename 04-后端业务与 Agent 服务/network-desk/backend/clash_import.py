"""Import only supported Clash node data; never execute imported global config."""
import json
import re
import yaml
from yaml.tokens import AliasToken, AnchorToken, BlockMappingStartToken, BlockSequenceStartToken, FlowMappingStartToken, FlowSequenceStartToken, BlockEndToken, FlowMappingEndToken, FlowSequenceEndToken

TYPES = {'ss', 'vmess', 'trojan', 'vless', 'hysteria2', 'socks5', 'http'}
FIELDS = {'name','type','server','port','uuid','password','cipher','alterId','username','udp','tls','servername','sni','skip-cert-verify','network','ws-opts','grpc-opts','reality-opts','client-fingerprint','flow','alpn','obfs','obfs-password','up','down','tfo','ip-version'}


def parse_clash(raw):
    if not isinstance(raw,str) or len(raw.encode())>2_000_000:
        raise ValueError('Clash配置过大')
    depth=0
    for token in yaml.scan(raw):
        if isinstance(token,(AliasToken,AnchorToken)):raise ValueError('Clash配置不支持锚点或别名')
        if isinstance(token,(BlockMappingStartToken,BlockSequenceStartToken,FlowMappingStartToken,FlowSequenceStartToken)):depth+=1
        if depth>12:raise ValueError('Clash配置嵌套过深')
        if isinstance(token,(BlockEndToken,FlowMappingEndToken,FlowSequenceEndToken)):depth-=1
    value=yaml.safe_load(raw)
    if not isinstance(value,dict) or not isinstance(value.get('proxies'),list):
        raise ValueError('需要包含proxies节点列表的Clash配置；不支持远程proxy-providers')
    if not 0<len(value['proxies'])<=500:raise ValueError('Clash节点数量应为1至500')
    nodes=[];rejected=0;names=set()
    for row in value['proxies']:
        if not isinstance(row,dict) or row.get('type') not in TYPES:
            rejected+=1;continue
        node={key:item for key,item in row.items() if key in FIELDS}
        kind=node['type'];host=node.get('server');port=node.get('port')
        if not isinstance(host,str) or not host or re.search(r'[\s/@\\\x00-\x1f]',host):raise ValueError('Clash节点服务器格式无效')
        if type(port) is not int or not 1<=port<=65535:raise ValueError('Clash节点端口无效')
        required={'ss':('cipher','password'),'vmess':('uuid',),'vless':('uuid',),'trojan':('password',),'hysteria2':('password',)}.get(kind,())
        if any(not isinstance(node.get(key),str) or not node[key] for key in required):raise ValueError('Clash节点缺少必要凭据')
        for key in ('ws-opts','grpc-opts','reality-opts'):
            if key in node and not isinstance(node[key],dict):raise ValueError('Clash传输配置格式无效')
        # Only scalar/list/map JSON data, with bounded nesting; no constructors or file/provider hooks.
        def check(item,depth=0):
            if depth>6:raise ValueError('Clash节点配置嵌套过深')
            if item is None or type(item) in (str,int,float,bool):return
            if isinstance(item,list):
                for v in item:check(v,depth+1)
            elif isinstance(item,dict):
                for k,v in item.items():
                    if not isinstance(k,str):raise ValueError('Clash配置键必须是字符串')
                    check(v,depth+1)
            else:raise ValueError('Clash节点包含不支持的数据类型')
        check(node)
        name=row.get('name')
        name=name if isinstance(name,str) and name.strip() else f'{kind}-{len(nodes)+1}'
        name=re.sub(r'[\x00-\x1f\x7f]','',name)[:80]
        base=name;i=2
        while name in names:name=f'{base} ({i})';i+=1
        node['name']=name;names.add(name);nodes.append(node)
    if not nodes:raise ValueError('Clash配置没有可用的受支持节点')
    json.dumps(nodes,allow_nan=False)
    return nodes,rejected
