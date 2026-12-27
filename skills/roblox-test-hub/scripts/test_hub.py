#!/usr/bin/env python3
"""Coordinate the private preview hub; release synchronizes enabled presentation through roblox-cloud."""
from __future__ import annotations
import argparse
import contextlib
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time
import uuid

DEFAULT_STATE=Path.home()/'.local/state/codex/roblox-test-hub'
MAX_JSON=5*1024*1024
MAX_PLACE=100*1024*1024
SCHEMA=1


def require(ok,message):
    if not ok:raise ValueError(message)


def stamp():return dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z')


def digest(raw):return hashlib.sha256(raw).hexdigest()


def encoded(value):return (json.dumps(value,indent=2,ensure_ascii=False,allow_nan=False)+'\n').encode()


def positive(value,name):
    require(type(value)is int and 0<value<=9007199254740991,name+' must be a positive safe integer')
    return value


def timestamp(value,name):
    require(isinstance(value,str),name+' must be an ISO timestamp')
    try:parsed=dt.datetime.fromisoformat(value.replace('Z','+00:00'))
    except ValueError:raise ValueError(name+' must be an ISO timestamp')from None
    require(parsed.tzinfo is not None,name+' requires a timezone')
    return value


def regular_bytes(path,max_bytes,private=False):
    path=Path(path)
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC)
    with os.fdopen(fd,'rb')as file:
        s=os.fstat(file.fileno())
        require(stat.S_ISREG(s.st_mode)and s.st_uid==os.getuid(),'Input must be an owned regular file')
        require(0<s.st_size<=max_bytes,'Input is empty or exceeds its size limit')
        if private:require(not(s.st_mode&0o077),'State file must have mode0600')
        raw=file.read(max_bytes+1)
        require(len(raw)==s.st_size and len(raw)<=max_bytes,'Input changed during read')
    return raw


def read_json(path,private=False):
    raw=regular_bytes(path,MAX_JSON,private)
    value=json.loads(raw)
    require(isinstance(value,dict),'Expected one JSON object')
    return value,raw


def atomic(path,raw):
    path=Path(path);temporary=path.parent/('.'+path.name+'.'+uuid.uuid4().hex+'.tmp')
    fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    try:
        with os.fdopen(fd,'wb')as file:file.write(raw);file.flush();os.fsync(file.fileno())
        os.replace(temporary,path)
        directory=os.open(path.parent,os.O_DIRECTORY|os.O_RDONLY)
        try:os.fsync(directory)
        finally:os.close(directory)
    finally:
        if temporary.exists():temporary.unlink()


def immutable(path,raw):
    path=Path(path);path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    try:fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    except FileExistsError:
        require(regular_bytes(path,max(len(raw),1))==raw,'Immutable evidence already exists with different bytes')
        return
    with os.fdopen(fd,'wb')as file:file.write(raw);file.flush();os.fsync(file.fileno())


def identity(pid):
    positive(pid,'Owner PID')
    try:
        raw=Path('/proc')/str(pid)/'stat'
        fields=raw.read_text().rsplit(')',1)[1].split()
        if fields[0]=='Z':return None
        return {'pid':pid,'startTimeTicks':fields[19],'bootId':Path('/proc/sys/kernel/random/boot_id').read_text().strip()}
    except (FileNotFoundError,ProcessLookupError):return None
    except (OSError,IndexError):raise RuntimeError('Cannot verify owner process identity; preserve its lease')from None


def alive(owner):return identity(owner['pid'])==owner


def new_state():return {'schemaVersion':SCHEMA,'hub':None,'projects':{},'lease':None,'lastCompletedOperation':None}


def state_dir(path,create=False):
    path=Path(path).expanduser().absolute()
    if not path.exists():
        if not create:return path
        path.mkdir(mode=0o700,parents=True)
    s=path.lstat()
    require(stat.S_ISDIR(s.st_mode)and s.st_uid==os.getuid()and not(s.st_mode&0o077),'State directory must be an owned mode0700 directory, without symlinks')
    return path


def load(path):
    registry=path/'registry.json'
    if not registry.exists():return new_state()
    x,_=read_json(registry,True)
    require(x.get('schemaVersion')==SCHEMA and isinstance(x.get('projects'),dict),'Unsupported registry schema')
    return x


@contextlib.contextmanager
def mutate(path,timeout=5):
    path=state_dir(path,True)
    fd=os.open(path/'registry.lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_CLOEXEC,0o600)
    with os.fdopen(fd,'a')as lock:
        s=os.fstat(lock.fileno());require(stat.S_ISREG(s.st_mode)and s.st_uid==os.getuid()and not(s.st_mode&0o077),'Unsafe state mutex')
        deadline=time.monotonic()+timeout
        while True:
            try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);break
            except BlockingIOError:
                if time.monotonic()>=deadline:raise RuntimeError('Another registry operation is active; no changes made')from None
                time.sleep(.05)
        x=load(path)
        yield path,x
        atomic(path/'registry.json',encoded(x))


def lease_for(x,token,active=False):
    lease=x.get('lease');require(isinstance(lease,dict)and lease.get('token')==token,'Lease token differs or no lease is held')
    if active:
        require(alive(lease['owner']),'Lease owner exited or changed identity; reconcile before new work')
        require(time.time()<lease['expiresAt'],'Lease expired; renew/reconcile before new work')
    return lease


def receipt_ref(path,raw):
    return {'path':str(Path(path).resolve()),'sha256':digest(raw),'bytes':len(raw)}


def retain_receipt(root,raw):
    p=root/'receipts'/(digest(raw)+'.json');immutable(p,raw);return receipt_ref(p,raw)


def hub_receipt(value):
    require(value.get('schemaVersion')==SCHEMA and value.get('status')=='private-hub-verified','Actual private-hub-verified receipt required')
    for key in ['universeId','startPlaceId','ownerUserId']:positive(value.get(key),key)
    require(value.get('privacy')=='Private'and value.get('ownerOnly')is True,'Receipt must verify private owner-only access')
    timestamp(value.get('observedAt'),'observedAt')
    require(isinstance(value.get('verificationMethod'),str)and value['verificationMethod'].strip(),'Record how live IDs and access were verified')


def reserve(path,thread,owner_pid,ttl=1800):
    require(isinstance(thread,str)and 1<=len(thread)<=200,'Thread identifier required')
    require(60<=ttl<=14400,'Lease lifetime must be60–14400seconds')
    owner=identity(owner_pid);require(owner is not None,'Owner process is not live in this host process view')
    with mutate(path)as(_,x):
        require(x.get('lease')is None,'Another publication lease exists; inspect status and reconcile, never auto-steal it')
        lease={'id':uuid.uuid4().hex,'token':uuid.uuid4().hex,'thread':thread,'owner':owner,'createdAt':stamp(),'expiresAt':time.time()+ttl,'phase':'idle','pending':None}
        x['lease']=lease
    return {'status':'reserved','leaseId':lease['id'],'token':lease['token'],'expiresAt':lease['expiresAt']}


def renew(path,token,ttl=1800):
    require(60<=ttl<=14400,'Lease lifetime must be60–14400seconds')
    with mutate(path)as(_,x):
        lease=lease_for(x,token);require(alive(lease['owner']),'Lease owner is no longer live; explicit recovery required')
        lease['expiresAt']=time.time()+ttl
    return {'status':'renewed','expiresAt':lease['expiresAt']}


def initialize(path,token,receipt_file,name='Roblox Test Hub'):
    receipt,raw=read_json(receipt_file);hub_receipt(receipt)
    require(isinstance(name,str)and 1<=len(name)<=80,'Hub name must be1–80characters')
    with mutate(path)as(root,x):
        lease=lease_for(x,token,True);require(lease['phase']=='idle','Finish/reconcile the pending publication first')
        candidate={'name':name,'universeId':receipt['universeId'],'startPlaceId':receipt['startPlaceId'],'ownerUserId':receipt['ownerUserId'],'privacy':'Private','ownerOnly':True,'url':'https://www.roblox.com/games/'+str(receipt['startPlaceId']),'verifiedAt':receipt['observedAt'],'verificationReceipt':retain_receipt(root,raw)}
        if x['hub']is not None:
            for key in ['universeId','startPlaceId','ownerUserId']:require(x['hub'][key]==candidate[key],'A permanent hub is already registered; do not replace its IDs')
            require(x['hub']['name']==candidate['name'],'Keep the existing registered hub name')
            same=all(x['hub'].get(k)==v for k,v in candidate.items())
            x['hub'].update(candidate)
            return {'status':'already_registered'if same else'private_verification_refreshed','hub':x['hub']}
        x['hub']=candidate
    return {'status':'registered','hub':candidate}


def safe_slot(slot):
    require(isinstance(slot,str)and re.fullmatch('[a-z][a-z0-9-]{0,63}',slot)is not None,'Slot must be a lowercase slug up to64characters')
    require(slot not in ['skybound','skybound-expedition','merge-of-top-games'],'Protected controller content is not an automatic preview target')
    return slot


def presentation_needs_sync(x):
    p=x.get('presentation')
    return isinstance(p,dict)and (p.get('pending')is not None or p.get('revision',0)>0
        and not(isinstance(p.get('applied'),dict)and p['applied'].get('experienceVerified')is True))


def source_snapshot(root,source):
    p=Path(source).expanduser().absolute()
    require(p.suffix.lower()in('.rbxl','.rbxlx'),'Source must be an actual saved .rbxl or .rbxlx place')
    require(not p.is_symlink(),'Source symlinks are not accepted')
    resolved=p.resolve(strict=True)
    require(not any(a=='merge_of_top_games'for a in resolved.parts),'Protected Skybound/controller sources require their separate workflow')
    raw=regular_bytes(p,MAX_PLACE);sha=digest(raw);snapshot=root/'sources'/(sha+p.suffix.lower());immutable(snapshot,raw)
    return {'path':str(resolved),'sha256':sha,'bytes':len(raw),'snapshot':str(snapshot)}


def target_proof(root,hub,slot,place_id,old,receipt_file=None):
    if slot=='hub':
        ref=hub['verificationReceipt'];value,raw=read_json(ref['path']);hub_receipt(value)
        require(value['startPlaceId']==place_id,'Hub verification target differs')
    elif receipt_file is not None:
        value,raw=read_json(receipt_file)
        require(value.get('schemaVersion')==SCHEMA and value.get('status')=='private-place-verified','Actual private-place-verified receipt required for a new child target')
        for key in ['universeId','placeId','ownerUserId']:positive(value.get(key),key)
        require(value['placeId']==place_id,'Child target receipt placeId differs')
        require(value.get('privacy')=='Private'and value.get('ownerOnly')is True,'Child target must be private and owner-only')
        timestamp(value.get('observedAt'),'observedAt')
        require(isinstance(value.get('verificationMethod'),str)and value['verificationMethod'].strip(),'Record how target membership/ownership was observed')
        ref=retain_receipt(root,raw)
    else:
        require(old is not None and isinstance(old.get('targetVerificationReceipt'),dict),'New child target needs --target-receipt from actual Studio/dashboard verification')
        ref=old['targetVerificationReceipt'];value,raw=read_json(ref['path'])
        require(value.get('status')=='private-place-verified'and value.get('placeId')==place_id,'Retained child target receipt differs')
    require(digest(raw)==ref['sha256']and len(raw)==ref['bytes'],'Retained target verification bytes changed')
    require(value.get('universeId')==hub['universeId']and value.get('ownerUserId')==hub['ownerUserId'],'Target membership/owner differs from registered private hub')
    require(value.get('privacy')=='Private'and value.get('ownerOnly')is True,'Target proof is not private owner-only')
    return ref


def inspect_filtered_listing(root, snapshot, token):
    """Pin evidence of a moderated prior listing without retrying its metadata write."""
    lease = lease_for(snapshot, token, True)
    hub = snapshot['hub']
    require(lease['phase'] == 'idle' and hub['privacy'] == 'Private' and hub['ownerOnly'] is True,
            'Filtered listing recovery requires the idle private hub lease')
    presentation = snapshot.get('presentation') or {}
    pending = presentation.get('pending') or {}
    revision = positive(pending.get('revision'), 'Pending revision')
    fields = pending['fields']
    key = pending['idempotencyKey']
    sha = digest(encoded(fields))
    require(sha == pending['sha256'] and revision == presentation['revision'] and key.startswith('publication:')
            and presentation['releaseIds'].get(key, {}).get('revision') == revision,
            'Recovery requires a counted content release with unchanged listing fields')
    applied = presentation.get('applied') or {}
    require(applied.get('experienceVerified') is True and applied['revision'] == presentation['appliedRevision'] < revision,
            'Missing prior verified experience baseline')
    receipts = root/'presentation-receipts'
    journal, raw = read_json(receipts/f'{revision}-{sha}.experience.json', True)
    text_fields = ('displayName', 'description')
    baseline = {k: applied['fields'][k] for k in text_fields}
    require(journal.get('schemaVersion') == SCHEMA and journal.get('revision') == revision
            and journal.get('fieldsSha256') == sha and journal.get('idempotencyKey') == key
            and journal.get('fields') == {k: fields[k] for k in text_fields}
            and journal.get('previousFields') == baseline
            and journal.get('status') in ('dispatch-started-outcome-unknown', 'response-received')
            and journal.get('placeId') == hub['startPlaceId']
            and all(journal.get(k) == hub[k] for k in ('universeId', 'ownerUserId')),
            'Earlier metadata journal does not match this revision, target and baseline')
    try:
        result = subprocess.run(['roblox-cloud', 'sync-test-hub-presentation', '--registry', str(root/'registry.json'),
                                 '--lease-token', token, '--inspect'], capture_output=True, text=True,
                                check=True, timeout=45)
    except (subprocess.SubprocessError, OSError):
        raise RuntimeError('Could not inspect the live listing; pending revision preserved') from None
    observation = json.loads(result.stdout)
    place = observation.get('root_place_fields') or {}
    asset = observation.get('fields') or {}
    require(observation.get('status') == 'inspected' and observation.get('read_only') is True
            and observation.get('revision') == revision and observation.get('place_id') == str(hub['startPlaceId'])
            and observation.get('universe_id') == str(hub['universeId']) and place.get('root') is True
            and place.get('path') == f"universes/{hub['universeId']}/places/{hub['startPlaceId']}"
            and observation.get('experience_fields') == baseline and asset.get('icon') == fields['icon']
            and all(isinstance(place.get(k), str) and re.fullmatch(r'#+', place[k])
                    and asset.get(k) == place[k] for k in text_fields),
            'Live readback does not prove a hash-filtered root and the earlier verified experience')
    def instant(value):
        return dt.datetime.fromisoformat(timestamp(value, 'Cloud timestamp').replace('Z', '+00:00'))
    require(instant(place.get('updateTime')) >= instant(journal.get('startedAt')),
            'Filtered root observation predates this metadata dispatch')
    return {'pending': pending, 'journalSha256': digest(raw), 'observedAt': stamp(), 'observation': observation}


def prepare(path,token,slot,source,place_id,name,target_receipt=None,replace_filtered_listing=False):
    safe_slot(slot);positive(place_id,'placeId');require(isinstance(name,str)and 1<=len(name)<=100,'Display name required')
    filtered = None
    if replace_filtered_listing:
        root = state_dir(path)
        snapshot = load(root)
        require(slot != 'hub' and slot in snapshot['projects'], 'Recovery requires an existing child slot')
        filtered = inspect_filtered_listing(root, snapshot, token)
    with mutate(path)as(root,x):
        lease=lease_for(x,token,True);hub=x['hub'];require(hub is not None,'Register the verified private hub first')
        require(lease['phase']=='idle','One pending/uncertain publication must be completed or reconciled first')
        if filtered:
            require(snapshot == x, 'Registry changed during listing inspection; inspect again')
            prior = filtered['pending']
            prefix = root/'presentation-receipts'/f"{prior['revision']}-{prior['sha256']}"
            require(not Path(str(prefix)+'.experience-repair.json').exists()
                    and digest(regular_bytes(str(prefix)+'.experience.json', MAX_JSON, True)) == filtered['journalSha256'],
                    'Prior metadata repair or journal change requires reconciliation first')
        require(filtered or not presentation_needs_sync(x),'Synchronize the pending hub presentation before preparing another content update')
        old=hub.get('lastPublished')if slot=='hub'else x['projects'].get(slot)
        if slot=='hub':require(place_id==hub['startPlaceId'],'Hub publication must keep its permanent startPlaceId')
        else:
            require(place_id!=hub['startPlaceId'],'Project content cannot overwrite the permanent hub entry place')
            require(not any(k!=slot and v['placeId']==place_id for k,v in x['projects'].items()),'This child place belongs to a different preview slot')
            old=x['projects'].get(slot)
            if old:require(old['placeId']==place_id,'Existing preview slot must retain its child place ID')
        target=target_proof(root,hub,slot,place_id,old,target_receipt)
        source_row=source_snapshot(root,source)
        pending={'operationId':uuid.uuid4().hex,'slot':slot,'name':name,'universeId':hub['universeId'],'placeId':place_id,'ownerUserId':hub['ownerUserId'],'source':source_row,'targetVerificationReceipt':target,'preparedAt':stamp()}
        if filtered:
            require(old.get('status') == 'published' and old.get('source', {}).get('sha256')
                    and old['source']['sha256'] != source_row['sha256'],
                    'Filtered listing recovery requires different content for a published child')
            pending['filteredListing'] = filtered
        lease.update(phase='prepared',pending=pending)
    return {'status':'prepared','pending':pending,'instruction':'Verify live target/private access, then mark-submitted immediately before the single external publication attempt'}


def submitted(path,token):
    with mutate(path)as(_,x):
        lease=lease_for(x,token,True);require(lease['phase']=='prepared','Only a prepared, unsubmitted operation can be dispatched')
        lease['phase']='submitted';lease['pending']['submittedAt']=stamp()
        operation=lease['pending']['operationId']
    return {'status':'submitted-recorded','operationId':operation,'instruction':'Perform the one external publication now. An unknown outcome must be reconciled, never retried automatically.'}


def uncertain(path,token,reason):
    require(isinstance(reason,str)and 1<=len(reason)<=1000,'A concise uncertainty reason required')
    with mutate(path)as(_,x):
        lease=lease_for(x,token);require(lease['phase']in('submitted','uncertain'),'No dispatched publication is pending')
        lease['phase']='uncertain';lease['pending']['uncertainReason']=reason;lease['pending']['uncertainAt']=stamp()
    return {'status':'uncertain-publication-held','instruction':'Inspect live place/version and reconcile actual evidence before another submit or release'}


def publication_receipt(value,pending,hub):
    require(value.get('schemaVersion')==SCHEMA and value.get('status')in('published','not-published'),'Actual published or definitive not-published receipt required')
    for key in ['universeId','placeId','ownerUserId']:positive(value.get(key),key)
    require(type(value.get('sourceBytes'))is int,'sourceBytes must be an integer')
    for key in ['operationId','slot','universeId','placeId','ownerUserId']:
        require(value.get(key)==pending[key],'Publication receipt does not match pending '+key)
    require(value.get('sourceSha256')==pending['source']['sha256']and value.get('sourceBytes')==pending['source']['bytes'],'Receipt source identity differs')
    require(value.get('privacy')=='Private'and value.get('ownerOnly')is True,'Private owner-only access verification required')
    require(value['universeId']==hub['universeId']and value['ownerUserId']==hub['ownerUserId'],'Target escaped the registered private hub')
    timestamp(value.get('observedAt'),'observedAt')
    require(isinstance(value.get('verificationMethod'),str)and value['verificationMethod'].strip(),'Record how actual publication outcome was verified')
    if value['status']=='published':positive(value.get('placeVersion'),'placeVersion')
    else:require(value.get('definitiveNoPublication')is True,'Timeout/unknown outcomes are not definitive no-publication receipts')


def compact_previous(row):
    if row is None:return None
    return {k:v for k,v in row.items()if k!='previous'}


def queue_presentation(x,key,input_sha=None):
    """Count one successful release and retain the exact metadata to synchronize."""
    p=x.get('presentation')
    if p is None:return
    require(isinstance(p,dict)and p.get('schemaVersion')==1,'Unsupported hub presentation state')
    releases=p['releaseIds']
    if key in releases:return
    revision=positive(p['revision']+1,'Hub release revision')
    builds=[]
    for slot,row in sorted(x['projects'].items(),key=lambda item:(item[1]['name'],item[0])):
        builds.append(row['name']+' v'+str(positive(row['placeVersion'],'Place version')))
    suffix='\n\nHub release: v'+str(revision)+'.'
    if builds:suffix+='\nBuilds: '+'; '.join(builds)+'.'
    description=p['baseDescription']+suffix
    require(len(description)<=1000,'Hub description exceeds 1000 characters; shorten its base description')
    fields={'displayName':'Test Hub v'+str(revision),'description':description,'icon':p['icon']}
    pending={'revision':revision,'idempotencyKey':key,'fields':fields,'sha256':digest(encoded(fields)),'preparedAt':stamp()}
    releases[key]={'revision':revision,'inputSha256':input_sha}
    p.update(revision=revision,pending=pending)


def configure_presentation(path,token,idempotency_key,base_description,icon_asset_id):
    require(isinstance(idempotency_key,str)and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}',idempotency_key),'Presentation idempotency key must be 1–128 simple characters')
    require(isinstance(base_description,str)and 1<=len(base_description.strip())<=800,'Base description must be 1–800 characters')
    base_description=base_description.strip()
    icon=str(icon_asset_id)
    require(re.fullmatch(r'[1-9][0-9]{0,19}',icon)is not None,'Icon must be a positive Image asset ID')
    key='metadata:'+idempotency_key
    sha=digest(encoded({'baseDescription':base_description,'icon':'assets/'+icon}))
    with mutate(path)as(_,x):
        lease=lease_for(x,token,True);require(lease['phase']=='idle','Finish/reconcile content publication before changing presentation')
        h=x.get('hub');require(isinstance(h,dict)and h.get('privacy')=='Private'and h.get('ownerOnly')is True,'Configure only the registered private owner-only hub')
        p=x.get('presentation')
        if p is None:
            p={'schemaVersion':1,'revision':0,'baseDescription':base_description,'icon':'assets/'+icon,'releaseIds':{},'pending':None,'appliedRevision':0,'applied':None}
            x['presentation']=p
        require(isinstance(p,dict)and p.get('schemaVersion')==1,'Unsupported hub presentation state')
        prior=p['releaseIds'].get(key)
        if prior:
            require(prior.get('inputSha256')==sha,'That presentation idempotency key already binds different input')
            return {'status':'already_configured','revision':prior['revision'],'title':'Test Hub v'+str(prior['revision'])}
        require(p.get('pending')is None or p['revision']==0,'Synchronize the pending hub presentation before changing it again')
        if p['revision'] and p['baseDescription']==base_description and p['icon']=='assets/'+icon:
            p['releaseIds'][key]={'revision':p['revision'],'inputSha256':sha}
            return {'status':'unchanged','revision':p['revision'],'title':'Test Hub v'+str(p['revision'])}
        p.update(baseDescription=base_description,icon='assets/'+icon)
        queue_presentation(x,key,sha)
        return {'status':'configured','revision':p['revision'],'title':p['pending']['fields']['displayName']}


def record(path,token,receipt_file):
    value,raw=read_json(receipt_file)
    with mutate(path)as(root,x):
        lease=lease_for(x,token)
        completed=x.get('lastCompletedOperation')
        if lease['phase']=='idle'and completed and completed.get('operationId')==value.get('operationId'):
            require(completed['receiptSha256']==digest(raw),'Completed operation has a different receipt')
            return {'status':'already_recorded','operationId':value['operationId']}
        require(lease['phase']in('submitted','uncertain'),'No dispatched publication to reconcile')
        pending=lease['pending'];publication_receipt(value,pending,x['hub'])
        # Re-hash our retained snapshot, not a mutable working source.
        require(digest(regular_bytes(pending['source']['snapshot'],MAX_PLACE))==pending['source']['sha256'],'Retained source snapshot changed')
        previous=x['hub'].get('lastPublished')if pending['slot']=='hub'else x['projects'].get(pending['slot'])
        if value['status']=='published'and previous:require(value['placeVersion']>previous['placeVersion'],'Published version must advance; do not overwrite version history')
        ref=retain_receipt(root,raw)
        publication={'name':pending['name'],'universeId':pending['universeId'],'placeId':pending['placeId'],'ownerUserId':pending['ownerUserId'],'source':pending['source'],'targetVerificationReceipt':pending['targetVerificationReceipt'],'placeVersion':value.get('placeVersion'),'publishedAt':value['observedAt'],'operationId':pending['operationId'],'receipt':ref,'status':'published','previous':compact_previous(previous)}
        event={'schemaVersion':SCHEMA,'operation':pending,'outcome':value['status'],'receipt':ref,'previousSuccessfulManifest':compact_previous(previous),'newSuccessfulManifest':publication if value['status']=='published'else None}
        immutable(root/'history'/(pending['operationId']+'.json'),encoded(event))
        if value['status']=='published':
            if pending['slot']=='hub':x['hub']['lastPublished']=publication
            else:x['projects'][pending['slot']]=publication
            queue_presentation(x,'publication:'+pending['operationId'])
        x['lastCompletedOperation']={'operationId':pending['operationId'],'receiptSha256':digest(raw),'outcome':value['status']}
        lease.update(phase='idle',pending=None)
    return {'status':'recorded','outcome':value['status'],'operationId':value['operationId'],'leaseStillHeld':True}


def record_initial(path,token,slot,source,receipt_file,target_receipt=None):
    """Record a verified Studio bootstrap publication, without pretending we submitted it."""
    safe_slot(slot);value,raw=read_json(receipt_file)
    require(value.get('schemaVersion')==SCHEMA and value.get('status')=='initial-publication-verified','Actual initial-publication-verified receipt required')
    require(value.get('slot')==slot,'Initial receipt slot differs')
    for key in ['universeId','placeId','ownerUserId','placeVersion']:positive(value.get(key),key)
    require(isinstance(value.get('name'),str)and 1<=len(value['name'])<=100,'Initial receipt name required')
    require(value.get('privacy')=='Private'and value.get('ownerOnly')is True,'Initial publication must be private owner-only')
    timestamp(value.get('observedAt'),'observedAt')
    require(isinstance(value.get('verificationMethod'),str)and value['verificationMethod'].strip(),'Record how the actual initial publication/version was verified')
    with mutate(path)as(root,x):
        lease=lease_for(x,token,True);require(lease['phase']=='idle','Finish/reconcile pending publication before initial-state recording')
        h=x['hub'];require(h is not None,'Register the private hub first')
        require(value['universeId']==h['universeId']and value['ownerUserId']==h['ownerUserId'],'Initial target is outside the registered private hub')
        if slot=='hub':
            require(value['placeId']==h['startPlaceId'],'Initial hub must retain permanent root place')
            old=h.get('lastPublished')
        else:
            require(value['placeId']!=h['startPlaceId'],'Child preview cannot overwrite hub root')
            require(not any(k!=slot and v['placeId']==value['placeId']for k,v in x['projects'].items()),'Child place belongs to another project slot')
            old=x['projects'].get(slot)
        if old is not None:
            require(old['receipt']['sha256']==digest(raw),'An initial publication is already registered; use normal update flow')
            return {'status':'already_recorded','slot':slot,'placeId':value['placeId']}
        target=target_proof(root,h,slot,value['placeId'],old,target_receipt)
        saved=source_snapshot(root,source)
        require(type(value.get('sourceBytes'))is int and value['sourceBytes']==saved['bytes']and value.get('sourceSha256')==saved['sha256'],'Initial receipt does not bind the exact saved source')
        ref=retain_receipt(root,raw);operation_id='bootstrap-'+digest(raw)[:32]
        row={'name':value['name'],'universeId':h['universeId'],'placeId':value['placeId'],'ownerUserId':h['ownerUserId'],'source':saved,'targetVerificationReceipt':target,'placeVersion':value['placeVersion'],'publishedAt':value['observedAt'],'operationId':operation_id,'receipt':ref,'status':'published','previous':None}
        event={'schemaVersion':SCHEMA,'kind':'initial-record-only','submittedByHelper':False,'outcome':'published','receipt':ref,'previousSuccessfulManifest':None,'newSuccessfulManifest':row}
        immutable(root/'history'/(operation_id+'.json'),encoded(event))
        if slot=='hub':h['lastPublished']=row
        else:x['projects'][slot]=row
        queue_presentation(x,'publication:'+operation_id)
    return {'status':'initial_publication_recorded','slot':slot,'placeId':value['placeId'],'submittedByHelper':False,'leaseStillHeld':True}


def release(path,token):
    # Never hold the registry mutex while calling a process which also needs it.
    root=state_dir(path);x=load(root);lease=lease_for(x,token)
    require(lease['phase']in('idle','prepared'),'Dispatched/uncertain publication cannot be released without reconciliation')
    if presentation_needs_sync(x):
        try:
            result=subprocess.run(['roblox-cloud','sync-test-hub-presentation','--registry',str(root/'registry.json'),'--lease-token',token],capture_output=True,text=True,timeout=125,check=False)
        except (subprocess.SubprocessError,OSError):
            raise RuntimeError('Hub presentation sync could not finish; lease and pending metadata retained. Reconcile the safe sync command before retrying release.')from None
        if result.returncode!=0:
            lines=result.stderr.strip().splitlines()
            detail=lines[-1]if lines and lines[-1].startswith('roblox-cloud: ')and len(lines[-1])<=1000 else 'Safe sync failed; inspect its retained presentation journal.'
            pending=x['presentation'].get('pending')or x['presentation'].get('applied')or{}
            journal=root/'presentation-receipts'/(str(pending['revision'])+'-'+pending['sha256']+'.json')
            raise RuntimeError('Hub content is recorded but presentation sync failed; lease retained. '+detail+' Journal (when dispatch began): '+str(journal)+'. Reconcile sync, then retry release; do not republish content.')
    with mutate(path)as(_,x):
        lease=lease_for(x,token);require(lease['phase']in('idle','prepared'),'Dispatched/uncertain publication cannot be released without reconciliation')
        require(not presentation_needs_sync(x),'Hub presentation still awaits verified experience/icon readback; lease retained')
        x['lease']=None
    return {'status':'released'}


def recover(path,lease_id,thread,owner_pid,evidence):
    value,raw=read_json(evidence)
    require(value.get('schemaVersion')==SCHEMA and value.get('status')=='lease-recovery-reviewed'and value.get('leaseId')==lease_id,'Actual lease-recovery-reviewed evidence required')
    timestamp(value.get('observedAt'),'observedAt');require(isinstance(value.get('reason'),str)and value['reason'].strip(),'Recovery reason required')
    owner=identity(owner_pid);require(owner is not None,'New owner process is not live')
    with mutate(path)as(root,x):
        lease=x.get('lease');require(lease is not None and lease['id']==lease_id,'Existing lease changed')
        require(not alive(lease['owner']),'Existing lease owner is still live; preserve it even if its time expired')
        lease.update(token=uuid.uuid4().hex,thread=thread,owner=owner,expiresAt=time.time()+1800,recoveryReceipt=retain_receipt(root,raw))
        if lease['phase']=='submitted':lease['phase']='uncertain'
        token=lease['token'];phase=lease['phase']
    return {'status':'lease-recovered-not-retried','token':token,'phase':phase,'instruction':'Reconcile any pending outcome before new work'}


def status(path):
    root=state_dir(path);x=load(root)
    lease=x.get('lease');summary=None
    if lease:
        summary={k:v for k,v in lease.items()if k not in ['token','pending']}
        summary.update(ownerAlive=alive(lease['owner']),expired=time.time()>=lease['expiresAt'])
        if lease.get('pending'):summary['pending']=lease['pending']
    return {'schemaVersion':SCHEMA,'configured':x.get('hub')is not None,'state':str(root),'hub':x.get('hub'),'projects':x.get('projects',{}),'lease':summary,'presentation':x.get('presentation'),'networkRequestsSent':0}


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--state',type=Path,default=DEFAULT_STATE)
    sub=p.add_subparsers(dest='command',required=True)
    sub.add_parser('status')
    a=sub.add_parser('reserve');a.add_argument('--thread',required=True);a.add_argument('--owner-pid',type=int,required=True);a.add_argument('--ttl',type=int,default=1800)
    a=sub.add_parser('renew');a.add_argument('--token',required=True);a.add_argument('--ttl',type=int,default=1800)
    a=sub.add_parser('init-record');a.add_argument('--token',required=True);a.add_argument('--receipt',type=Path,required=True);a.add_argument('--name',default='Roblox Test Hub')
    a=sub.add_parser('prepare');a.add_argument('--token',required=True);a.add_argument('--slot',required=True);a.add_argument('--source',type=Path,required=True);a.add_argument('--place-id',type=int,required=True);a.add_argument('--name',required=True);a.add_argument('--target-receipt',type=Path);a.add_argument('--replace-filtered-listing',action='store_true',help='Allow a genuinely new child build to supersede an observed hash-filtered release title after successful publication')
    a=sub.add_parser('record-initial');a.add_argument('--token',required=True);a.add_argument('--slot',required=True);a.add_argument('--source',type=Path,required=True);a.add_argument('--receipt',type=Path,required=True);a.add_argument('--target-receipt',type=Path)
    a=sub.add_parser('mark-submitted');a.add_argument('--token',required=True)
    a=sub.add_parser('mark-uncertain');a.add_argument('--token',required=True);a.add_argument('--reason',required=True)
    a=sub.add_parser('record');a.add_argument('--token',required=True);a.add_argument('--receipt',type=Path,required=True)
    a=sub.add_parser('configure-presentation');a.add_argument('--token',required=True);a.add_argument('--idempotency-key',required=True);a.add_argument('--description-file',type=Path,required=True);a.add_argument('--icon-asset-id',required=True)
    a=sub.add_parser('release');a.add_argument('--token',required=True)
    a=sub.add_parser('recover');a.add_argument('--lease-id',required=True);a.add_argument('--thread',required=True);a.add_argument('--owner-pid',type=int,required=True);a.add_argument('--evidence',type=Path,required=True)
    a=p.parse_args(argv)
    try:
        if a.command=='status':result=status(a.state)
        elif a.command=='reserve':result=reserve(a.state,a.thread,a.owner_pid,a.ttl)
        elif a.command=='renew':result=renew(a.state,a.token,a.ttl)
        elif a.command=='init-record':result=initialize(a.state,a.token,a.receipt,a.name)
        elif a.command=='prepare':result=prepare(a.state,a.token,a.slot,a.source,a.place_id,a.name,a.target_receipt,a.replace_filtered_listing)
        elif a.command=='record-initial':result=record_initial(a.state,a.token,a.slot,a.source,a.receipt,a.target_receipt)
        elif a.command=='mark-submitted':result=submitted(a.state,a.token)
        elif a.command=='mark-uncertain':result=uncertain(a.state,a.token,a.reason)
        elif a.command=='record':result=record(a.state,a.token,a.receipt)
        elif a.command=='configure-presentation':result=configure_presentation(a.state,a.token,a.idempotency_key,regular_bytes(a.description_file,6400).decode('utf-8'),a.icon_asset_id)
        elif a.command=='release':result=release(a.state,a.token)
        elif a.command=='recover':result=recover(a.state,a.lease_id,a.thread,a.owner_pid,a.evidence)
        print(json.dumps(result,ensure_ascii=False,allow_nan=False));return 0
    except (ValueError,RuntimeError,OSError,json.JSONDecodeError)as error:
        print(json.dumps({'status':'refused','error':str(error)},ensure_ascii=False),file=sys.stderr);return 2


if __name__=='__main__':raise SystemExit(main())
