export type GitHubKind='issue'|'pull'
export interface GitHubReference {
 kind: GitHubKind
 url: string
 owner?: string
 repo?: string
 number?: number
 title?: string
 description?: string
 criteria?: string
 commit_url?: string
}
export const githubIssueField='github_issue_url'
export function normalizeGitHubReference(raw:unknown,kind:GitHubKind):string{
 if(typeof raw!=='string'||raw.length>1000)return ''
 const value=raw.trim()
 // Mirror the API allowlist: a GitHub link, never a general-purpose URL loader.
 const parts=value.match(/^https:\/\/github\.com\/([A-Za-z0-9][A-Za-z0-9-]{0,38})\/([A-Za-z0-9_.-]{1,100})\/(issues|pull)\/([1-9][0-9]{0,9})\/?(?:[?#][^\s\\]*)?$/i)
 if(!parts||parts[3]!== (kind==='issue'?'issues':'pull')||parts[2]!.endsWith('.'))return ''
 return 'https://github.com/'+parts.slice(1,5).join('/')
}
export function applyIssuePreview<T extends Record<string,any>>(form:T,reference:GitHubReference):T {
 const url=normalizeGitHubReference(reference.url,'issue')
 if(!url)return form
 const result:Record<string,any>={...form,fields:{...form.fields,[githubIssueField]:url}}
 for(const [target,source,limit] of [['title','title',200],['description','description',12000],
  ['acceptance_criteria','criteria',4000]] as const){
  const value=reference[source]
  if(!String(result[target]||'').trim()&&typeof value==='string')result[target]=value.slice(0,limit)
 }
 return result as T
}
export function addPullEvidence(existing:unknown,reference:GitHubReference):string{
 const url=normalizeGitHubReference(reference.url,'pull')
 const links=String(existing||'').split('\n').map(value=>value.trim()).filter(Boolean)
 if(!url)return links.join('\n')
 const repo=url.slice(0,url.lastIndexOf('/pull/'))
 const commit=reference.commit_url
 const validCommit=typeof commit==='string'&&commit.startsWith(repo+'/commit/')&&
   /^[0-9a-f]{40}$/.test(commit.slice((repo+'/commit/').length))
 return [...new Set([...links,url,...(validCommit?[commit]:[])])].join('\n')
}
