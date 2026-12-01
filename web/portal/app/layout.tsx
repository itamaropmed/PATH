import type { Metadata } from 'next';
import './globals.css';
export const metadata:Metadata={title:{default:'PATH — Make better decisions, together.',template:'%s · PATH'},description:'Learn to model, generate pathways and optimize compatible decisions with PATH. Tutorials, benchmark evidence and license access.',icons:{icon:'/path-mark.png'}};
export default function RootLayout({children}:{children:React.ReactNode}){return <html lang="en"><body>{children}</body></html>}
