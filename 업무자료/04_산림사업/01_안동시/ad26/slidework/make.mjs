import fs from 'node:fs/promises';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
import {createRequire} from 'node:module';
const runtime = 'C:/Users/gksal/.cache/codex-runtimes/codex-primary-runtime/dependencies';
const skill = 'C:/Users/gksal/.codex/plugins/cache/openai-primary-runtime/presentations/26.1207.11428/skills/presentations/container_tools';
const nm=runtime+'/node/node_modules';
process.env.RUNTIME_NODE_MODULES = nm;
const require = createRequire(nm+'/entry.js');
const imp = f => import(pathToFileURL(f).href);
const {Presentation,PresentationFile} = await imp(require.resolve('@oai/artifact-tool'));
const {defineLayoutSlot,fillLayoutSlot,addSlideNumber} = await imp(skill+'/native_layout_slots.mjs');
const {finalizePresentation,applyPresentationChartFont,makeSpeakerNotesParagraphs} = await imp(skill+'/artifact_tool_utils.mjs');
const dir=process.cwd(), ab=path.dirname(dir), photoPaths=JSON.parse(await fs.readFile('cands.json','utf-8'));
const f='Malgun Gothic', fontPolicy={basis:'design',families:[f]};

const stem='a4v3'; const candidatePath=path.join(dir,'ready3.pptx');
 const tableOwners=[2,3,4,5,6,9,10,11,12,13];
 const coreLink = fs.link;
 fs.link=async (a,b)=>{
  if(![a,b].every(p=>path.resolve(p).startsWith(dir+path.sep)))throw Error('Publication path outside task');
  await fs.copyFile(a,b,fs.constants.COPYFILE_EXCL);
 };
 const R=await finalizePresentation({
  workspaceDir:dir,candidatePath,finalPath:path.join(dir,'internal','checked-'+stem+'.pptx'),pythonExecutable:runtime+'/python/python.exe',
  integrityValidatorPath:skill+'/inspect_presentation_package_integrity.py',layoutValidatorPath:skill+'/inspect_presentation_layout_geometry.py',
  layoutArgs:['--expected-slide-size-emu','10692000,7560000','--validate-bullet-geometry',...tableOwners.flatMap(v=>['--require-native-table-slide',String(v)])],
  requiredNativeTableOwnerSlides:tableOwners,requiredNativeChartOwnerSlides:[3],materializeLiteralChartWorkbooks:false,
  
  fontPolicy,verifyArtifactToolImport:true,receiptPath:path.join(dir,stem+'.validation.json')
 });console.log('Validated');
