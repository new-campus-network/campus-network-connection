import test from 'node:test';
import assert from 'node:assert/strict';
import {sendsOnEnter} from './chat-input.mjs';
test('Enter sends, Shift+Enter edits a newline',()=>{
  assert.equal(sendsOnEnter({key:'Enter',nativeEvent:{}}),true);
  assert.equal(sendsOnEnter({key:'Enter',shiftKey:true,nativeEvent:{}}),false);
});
test('IME candidate confirmation and key repetition never submit',()=>{
  for (const event of [{isComposing:true},{keyCode:229}])
    assert.equal(sendsOnEnter({key:'Enter',nativeEvent:event}),false);
  assert.equal(sendsOnEnter({key:'Enter',repeat:true,nativeEvent:{}}),false);
  assert.equal(sendsOnEnter({key:'a',nativeEvent:{}}),false);
});
