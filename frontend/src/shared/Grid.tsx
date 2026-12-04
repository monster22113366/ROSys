import {useEffect,useState} from 'react'
import {flexRender,getCoreRowModel,getSortedRowModel,getPaginationRowModel,useReactTable,type ColumnDef,type SortingState} from '@tanstack/react-table'

interface GridProps<T> {rows:T[]; columns:ColumnDef<T,any>[]; select?:(row:T)=>void; selected?:T; empty?:string; pageSize?:number; label?:string}

/** Sortable, paginated table. Sorting survives row changes; the page resets when the row set changes. */
export function Grid<T>({rows,columns,select,selected,empty='没有匹配的条目',pageSize=32,label}:GridProps<T>){
  const [sorting,setSorting]=useState<SortingState>([])
  const [pagination,setPagination]=useState({pageIndex:0,pageSize})
  useEffect(()=>setPagination(p=>({...p,pageIndex:0})),[rows])
  const table=useReactTable({data:rows,columns,state:{sorting,pagination},onSortingChange:setSorting,onPaginationChange:setPagination,
    getCoreRowModel:getCoreRowModel(),getSortedRowModel:getSortedRowModel(),getPaginationRowModel:getPaginationRowModel(),autoResetPageIndex:false})
  const sortMark=(s:false|'asc'|'desc')=>s==='asc'?' ↑':s==='desc'?' ↓':''
  return <>
    <div className="scroll"><table aria-label={label}>
      <thead>{table.getHeaderGroups().map(g=><tr key={g.id}>{g.headers.map(h=><th key={h.id} aria-sort={h.column.getIsSorted()==='asc'?'ascending':h.column.getIsSorted()==='desc'?'descending':'none'}>
        <button onClick={h.column.getToggleSortingHandler()}>{flexRender(h.column.columnDef.header,h.getContext())}{sortMark(h.column.getIsSorted())}</button></th>)}</tr>)}</thead>
      <tbody>{table.getRowModel().rows.map(r=><tr key={r.id} tabIndex={select?0:undefined} aria-selected={selected===r.original||undefined}
        onKeyDown={e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();select?.(r.original)}
          if(e.key==='ArrowDown')(e.currentTarget.nextElementSibling as HTMLElement|null)?.focus()
          if(e.key==='ArrowUp')(e.currentTarget.previousElementSibling as HTMLElement|null)?.focus()}}
        onClick={()=>select?.(r.original)}>{r.getVisibleCells().map(c=><td key={c.id}>{flexRender(c.column.columnDef.cell,c.getContext())}</td>)}</tr>)}</tbody>
    </table>{rows.length===0&&<p className="empty">{empty}</p>}</div>
    <footer><span>{rows.length} 条</span>
      <button disabled={!table.getCanPreviousPage()} onClick={()=>table.previousPage()}>上一页</button>
      <span className="page">{table.getState().pagination.pageIndex+1} / {Math.max(1,table.getPageCount())}</span>
      <button disabled={!table.getCanNextPage()} onClick={()=>table.nextPage()}>下一页</button></footer>
  </>
}
