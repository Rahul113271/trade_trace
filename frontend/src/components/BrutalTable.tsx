import type { ReactNode } from 'react'

type BrutalTableProps = {
  headers: ReactNode[]
  children: ReactNode
  empty?: ReactNode
  isEmpty?: boolean
}

export function BrutalTable({ headers, children, empty, isEmpty = false }: BrutalTableProps) {
  return (
    <>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              {headers.map((h, i) => (
                <th key={i}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>{children}</tbody>
        </table>
      </div>
      {isEmpty && empty}
    </>
  )
}
