import {describe,expect,it} from 'vitest'
import {addPullEvidence, applyIssuePreview, normalizeGitHubReference} from '../src/githubReference'

describe('GitHub preview inserts evidence only when selected',()=>{
 it('accepts only a canonical GitHub issue or pull request',()=>{
  expect(normalizeGitHubReference('https://github.com/A/B/issues/12?ref=chat#issuecomment-3','issue')).toBe('https://github.com/A/B/issues/12')
  for(const value of ['https://github.com.evil/A/B/issues/12','https://github.com@evil/A/B/issues/12','http://github.com/a/b/issues/12',
    'https://github.com/a/b/pull/12','https://github.com/a/../issues/12','https://github.com/a/b/issues/0','https://github.com/a/b/issues/%31']){
   expect(normalizeGitHubReference(value,'issue')).toBe('')
  }
 })
 it('fills blank values without overwriting an existing draft',()=>{
  const before={title:'用户标题',description:'',acceptance_criteria:'用户的准入条件',fields:{foo:'bar'}}
  const after=applyIssuePreview(before,{kind:'issue',url:'https://github.com/a/b/issues/12',title:'Issue title',description:'说明',criteria:'对方的标准'})
  expect(after).toEqual({title:'用户标题',description:'说明',acceptance_criteria:'用户的准入条件',fields:{foo:'bar',github_issue_url:'https://github.com/a/b/issues/12'}})
  expect(before.description).toBe('')
 })
 it('deduplicates links and accepts commits only from the matching repository',()=>{
  const url='https://github.com/A/B/pull/12', commit='https://github.com/A/B/commit/'+'a'.repeat(40)
  expect(addPullEvidence(url,{kind:'pull',url,commit_url:commit})).toBe(url+'\n'+commit)
  expect(addPullEvidence('',{kind:'pull',url,commit_url:commit.replace('/B/','/C/')})).toBe(url)
 })
})
