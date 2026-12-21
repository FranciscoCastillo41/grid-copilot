import { Component, type ReactNode } from 'react';
import { Failure } from '@/ui/Failure';
import styles from './PaneBoundary.module.css';

type Props = { name: string; children: ReactNode };
type State = { error: Error | null };

/** One crashed pane must never blank the console: the others keep running. (React has no hook for this.) */
export class PaneBoundary extends Component<Props, State> {
  override state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  override render() {
    if (this.state.error === null) return this.props.children;
    return (
      <div className={styles.pane}>
        <Failure
          title={`${this.props.name} stopped working`}
          error={this.state.error}
          onRetry={() => this.setState({ error: null })}
        />
      </div>
    );
  }
}
