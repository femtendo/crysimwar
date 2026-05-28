/**
 * ChatOverlay - Displays LLM reasoning (two-column: Civ A blue, Civ B red)
 * and game events in a drawer at the bottom of the screen.
 */
import { useState, useEffect, useRef } from 'react';
import { GameEvent, LLMCall } from './types';

interface ChatOverlayProps {
    events: GameEvent[];
    llmCalls: LLMCall[];
}

export default function ChatOverlay({ events, llmCalls }: ChatOverlayProps) {
    const [tab, setTab] = useState<'ai' | 'events'>('ai');
    const [collapsed, setCollapsed] = useState(false);
    const eventsRef = useRef<HTMLDivElement>(null);
    const aColRef = useRef<HTMLDivElement>(null);
    const bColRef = useRef<HTMLDivElement>(null);

    const isNearBottom = (el: HTMLDivElement): boolean => {
        return el.scrollHeight - el.scrollTop - el.clientHeight < 50;
    };

    // Auto-scroll to bottom when new items arrive (only if already near bottom)
    useEffect(() => {
        if (eventsRef.current && isNearBottom(eventsRef.current)) {
            eventsRef.current.scrollTop = eventsRef.current.scrollHeight;
        }
    }, [events]);

    useEffect(() => {
        if (aColRef.current && isNearBottom(aColRef.current)) {
            aColRef.current.scrollTop = aColRef.current.scrollHeight;
        }
    }, [llmCalls]);

    useEffect(() => {
        if (bColRef.current && isNearBottom(bColRef.current)) {
            bColRef.current.scrollTop = bColRef.current.scrollHeight;
        }
    }, [llmCalls]);

    if (collapsed) {
        return (
            <div
                className="fixed bottom-0 left-0 right-0 z-20 h-10 bg-gray-800 border-t border-gray-700 flex items-center px-4 cursor-pointer"
                onClick={() => setCollapsed(false)}
            >
                <span className="text-gray-400 text-sm">
                    ▲ AI Chat ({llmCalls.length} calls) · Events ({events.length})
                </span>
            </div>
        );
    }

    const aCalls = llmCalls.filter(c => c.civ_id === 'A');
    const bCalls = llmCalls.filter(c => c.civ_id === 'B');

    const renderCall = (call: LLMCall, tint: 'blue' | 'red') => {
        const isLeader = call.agent === 'leader';
        const bgClass = tint === 'blue'
            ? (isLeader ? 'bg-blue-900/30 border-l-2 border-blue-400' : 'bg-blue-900/10 border-l-2 border-blue-700')
            : (isLeader ? 'bg-red-900/30 border-l-2 border-red-400' : 'bg-red-900/10 border-l-2 border-red-700');

        return (
            <div key={`${call.civ_id}-${call.day}-${call.agent_id}`} className={`mb-2 p-2 rounded ${bgClass}`}>
                <div className="flex justify-between text-xs text-gray-400">
                    <span>Day {call.day} · {call.agent.toUpperCase()} ({call.agent_id})</span>
                </div>
                <p className={`mt-1 italic text-gray-200 ${isLeader ? 'text-sm' : 'text-xs'}`}>
                    &ldquo;{call.reasoning}&rdquo;
                </p>
                {call.directives && call.directives.length > 0 && (
                    <div className="mt-1 text-xs text-gray-500">
                        {call.directives.map((d, j) => (
                            <div key={j}>→ {d.priority}: {d.instruction?.substring(0, 60)}{d.instruction && d.instruction.length > 60 ? '...' : ''}</div>
                        ))}
                    </div>
                )}
                {call.policies && (
                    <div className="mt-1 text-xs text-gray-500">
                        Policy: {JSON.stringify(call.policies)}
                    </div>
                )}
                {call.orders_count !== undefined && (
                    <div className="mt-1 text-xs text-green-400">
                        ✓ {call.orders_count} orders{call.rejected_count ? `, ${call.rejected_count} rejected` : ''}
                    </div>
                )}
            </div>
        );
    };

    return (
        <div className="fixed bottom-0 left-0 right-0 z-20 h-80 bg-gray-900 border-t border-gray-700 flex flex-col">
            {/* Header */}
            <div className="flex items-center justify-between px-4 py-1 bg-gray-800 border-b border-gray-700 shrink-0">
                <div className="flex gap-4">
                    <button
                        onClick={() => setTab('ai')}
                        className={`text-sm ${tab === 'ai' ? 'text-white border-b-2 border-amber-400' : 'text-gray-400 hover:text-gray-200'}`}
                    >
                        AI Decisions ({llmCalls.length})
                    </button>
                    <button
                        onClick={() => setTab('events')}
                        className={`text-sm ${tab === 'events' ? 'text-white border-b-2 border-amber-400' : 'text-gray-400 hover:text-gray-200'}`}
                    >
                        Events ({events.length})
                    </button>
                </div>
                <button onClick={() => setCollapsed(true)} className="text-gray-400 text-sm hover:text-gray-200">
                    ▼ Collapse
                </button>
            </div>

            {/* Content */}
            <div className="flex-1 overflow-hidden">
                {tab === 'ai' ? (
                    <div className="flex h-full">
                        {/* Civ A column */}
                        <div ref={aColRef} className="w-1/2 border-r border-gray-700 overflow-y-auto p-2">
                            <h3 className="text-blue-400 text-xs font-bold mb-1 sticky top-0 bg-gray-900 py-1">CIV A</h3>
                            {aCalls.length === 0 ? (
                                <p className="text-gray-600 italic text-xs">No AI decisions yet...</p>
                            ) : (
                                aCalls.map((call) => renderCall(call, 'blue'))
                            )}
                        </div>
                        {/* Civ B column */}
                        <div ref={bColRef} className="w-1/2 overflow-y-auto p-2">
                            <h3 className="text-red-400 text-xs font-bold mb-1 sticky top-0 bg-gray-900 py-1">CIV B</h3>
                            {bCalls.length === 0 ? (
                                <p className="text-gray-600 italic text-xs">No AI decisions yet...</p>
                            ) : (
                                bCalls.map((call) => renderCall(call, 'red'))
                            )}
                        </div>
                    </div>
                ) : (
                    <div ref={eventsRef} className="overflow-y-auto p-2 h-full">
                        {events.slice(-50).length === 0 ? (
                            <p className="text-gray-600 italic text-xs">No events yet...</p>
                        ) : (
                            events.slice(-50).map((evt, i) => (
                                <div key={`${evt.tick}-${i}`} className="text-xs text-gray-400 py-0.5">
                                    <span className="text-amber-500">Day {evt.day}</span>{' '}
                                    <span className="text-gray-500">[{evt.civ}]</span>{' '}
                                    {evt.message}
                                </div>
                            ))
                        )}
                    </div>
                )}
            </div>
        </div>
    );
}
