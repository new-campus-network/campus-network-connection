import {test} from 'node:test';
import assert from 'node:assert/strict';
import {proxyInput} from '../proxy-input.mjs';
test('proxy material is kept on the local path',()=>{
  assert.deepEqual(proxyInput('帮我导入订阅 https://example.com/sub?token=fixture'),{url:'https://example.com/sub?token=fixture'});
  assert.ok(proxyInput('这是代理 trojan://fixture@example.com:443').text);
  assert.ok(proxyInput('```yaml\nproxies:\n  - name: fixture\n```').text.startsWith('proxies:'));
  assert.ok(proxyInput('{"proxies":[]}').text);
});
test('ordinary conversation is not treated as configuration',()=>{
  assert.equal(proxyInput('帮我检查网络'),null);
  assert.equal(proxyInput('打不开 https://example.com'),null);
});
