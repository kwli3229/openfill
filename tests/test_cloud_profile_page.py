"""Exercise profile form actions in Node without a live server or credentials."""

import shutil
import subprocess
import unittest
from pathlib import Path


@unittest.skipUnless(shutil.which("node"), "Node is required for browser action tests")
class CloudProfilePageTests(unittest.TestCase):
    def test_profile_actions_and_safe_profile_names(self):
        page = (Path(__file__).resolve().parents[1] / "photocraft/openfill_photocraft/static/index.html").read_text()
        start = page.index("async function profileAction(")
        end = page.index('$("cloud-profile").onchange', start)
        action = page[start:end]
        script = r"""
const assert=require('node:assert/strict');
const controls={
 'cloud-profile':{value:'first',selectedOptions:[{textContent:'First'}]},
 's-cloud_provider':{value:'openai'},'s-cloud_url':{value:'https://example.org/v1'},
 's-cloud_model':{value:'image-model'},'s-cloud_mask_mode':{value:'second_image'},
 's-request_timeout':{value:'120'},'cloud-key':{value:''}
};
const $=id=>controls[id];let loaded={cloud_profile_id:'first'};
let reply='New server',allow=true,saves=[],loads=0,notes=[];
const prompt=()=>reply,confirm=()=>allow;
async function post(path,body){saves.push({path,body})}
async function loadSettings(){loads++}
function settingsNote(...args){notes.push(args)}
ACTION
(async()=>{
 await profileAction('save',true);
 assert.equal(saves[0].body.id,'');
 assert.equal(saves[0].body.expected_profile_id,'first');
 assert.equal(saves[0].body.cloud_provider,'openai');
 assert.equal(saves[0].body.request_timeout,120);
 assert.ok(!Object.hasOwn(saves[0].body,'cloud_api_key'));
 assert.equal(controls['cloud-profile'].value,'first');
 controls['cloud-key'].value='new-key';reply='Renamed';
 await profileAction('save');
 assert.equal(saves[1].body.id,'first');assert.equal(saves[1].body.name,'Renamed');
 assert.equal(saves[1].body.cloud_api_key,'new-key');
 await profileAction('activate');
 assert.equal(saves[2].body.action,'activate');
 assert.ok(!Object.hasOwn(saves[2].body,'cloud_api_key'));
 await profileAction('duplicate');
 assert.equal(saves[3].body.action,'duplicate');
 assert.ok(!Object.hasOwn(saves[3].body,'cloud_url'));
 const count=saves.length;reply=null;await profileAction('save',true);
 allow=false;await profileAction('delete');assert.equal(saves.length,count);
 allow=true;await profileAction('delete');assert.equal(saves.at(-1).body.action,'delete');
 assert.equal(loads,5);
})().catch(e=>{console.error(e);process.exitCode=1});
""".replace("ACTION", action)
        result = subprocess.run([shutil.which("node"), "-e", script], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        # Names are text nodes, so endpoint profile names cannot inject page markup.
        self.assertIn("option.textContent=p.name", page)
        self.assertNotIn("option.innerHTML=p.name", page)
        self.assertIn("cloud_profile_id:loaded.cloud_profile_id", page)
