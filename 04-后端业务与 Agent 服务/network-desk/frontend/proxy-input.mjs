// Recognized proxy material is routed locally, never included in cloud chat.
export function proxyInput(text) {
  const value=text.trim();
  const fence=value.match(/```(?:ya?ml|json)?\s*\n([\s\S]*?)```/i);
  const content=fence?fence[1].trim():value;
  if(/(?:^|\n)\s*proxies\s*:/m.test(content))return {text:content.slice(content.search(/(?:^|\n)\s*(?:proxies|mixed-port|port|mode)\s*:/m)).trim()};
  if(content.startsWith('{')){try{if(Array.isArray(JSON.parse(content).proxies))return{text:content};}catch{/* Not a config. */}}
  const nodes=content.match(/(?:ss|vmess|trojan|socks5|vless|hy2|hysteria2):\/\/[^\s`]+/gi);
  if(nodes?.length)return{text:nodes.join('\n')};
  const urls=content.match(/https:\/\/[^\s`]+/gi);
  if(urls?.length===1 && (/^(https:\/\/\S+)$/.test(content)||/导入|订阅|配置|代理|clash/i.test(content)))return{url:urls[0]};
  return null;
}
