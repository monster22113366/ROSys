/** Read the JSON document embedded by the Python report writer into <script id="report-data">. */
export function readEmbedded(id='report-data'):unknown{
  const node=document.getElementById(id)
  if(!node?.textContent)throw new Error('报告缺少嵌入数据')
  return JSON.parse(node.textContent)
}
